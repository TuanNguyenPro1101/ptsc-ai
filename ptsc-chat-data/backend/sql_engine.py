from mdm import mdm_resolver, ENTITY_ALIASES
from metadata_registry import QUERY_COMPILER, REGISTRY
from schemas import EntityResolution, QueryPlan
from cache import get_query_cache, set_query_cache
from data_connector import build_data_connector
from learning_store import (
    ensure_learning_tables,
    lookup_semantic_sql_cache_postgres,
    lookup_semantic_sql_cache,
    retrieve_few_shots_postgres,
    retrieve_few_shots,
    upsert_semantic_sql_cache_postgres,
    upsert_semantic_sql_cache,
)
from llm import generate_sql
from metric_registry import effective_metric_names, get_current_org_template, metric_prompt_catalog
from semantic import SCHEMA_DDL, SCHEMA_COLUMNS, ALLOWED_TABLES, field_labels, load_current_schema_ddl, load_template_schema_ddl
from planner import (
    MECHANICAL_AUDITED_DETERMINISTIC_KPIS,
    build_query_plan,
    build_deterministic_sql,
    heuristic_plan,
)
from config import settings
import asyncio
import aiosqlite
import logging
import sqlite3
import re
import json
import os
import hashlib
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from prompts.sql import SQL_PROMPT_VERSION, SQL_SYSTEM_PROMPT  # noqa: F401

logger = logging.getLogger(__name__)

INTENT_KEYWORD_PATTERNS = {
    "customer": re.compile(r"(khách\s*hàng|khach\s*hang|customer)", flags=re.IGNORECASE),
    "contract": re.compile(r"(hợp\s*đồng|hop\s*dong|contract)", flags=re.IGNORECASE),
    "project": re.compile(r"(dự\s*án|du\s*an|project)", flags=re.IGNORECASE),
    "asset": re.compile(r"(tài\s*sản|tai\s*san|asset)", flags=re.IGNORECASE),
    "vendor": re.compile(r"(nhà\s*cung\s*cấp|nha\s*cung\s*cap|vendor|supplier)", flags=re.IGNORECASE),
    "work_package": re.compile(r"(gói\s*công\s*việc|goi\s*cong\s*viec|work\s*package|wbs)", flags=re.IGNORECASE),
    "employee": re.compile(r"(nhân\s*sự|nhan\s*su|employee|staff)", flags=re.IGNORECASE),
    "business_unit": re.compile(r"(đơn\s*vị\s*kinh\s*doanh|don\s*vi\s*kinh\s*doanh|business\s*unit|\bbu\b|offshore|onshore|marine)", flags=re.IGNORECASE),
    "service_type": re.compile(r"(dịch\s*vụ|dich\s*vu|service\s*type|service)", flags=re.IGNORECASE),
}

STRICT_SCHEMA_INTENTS = {
    "vendor",
    "asset",
    "work_package",
    "employee",
    "business_unit",
    "service_type",
}

INTENT_GUARDRAIL_INTENTS = STRICT_SCHEMA_INTENTS | {"customer", "project", "contract"}

ENTITY_TYPE_TO_DIMENSION = dict(REGISTRY.entity_type_to_dimension)

MEMORY_ID_LOOKUP_CONFIG = tuple(
    (spec.label_field, spec.id_field, spec.table)
    for spec in REGISTRY.entities
)

SQL_RESERVED_KEYWORDS = {
    "as", "on", "where", "group", "order", "limit", "join", "left", "right", "inner", "outer",
    "full", "cross", "having", "union", "select", "from", "by", "and", "or", "desc", "asc",
}

KNOWN_FIELD_NAMES = {
    *(field.lower() for columns in SCHEMA_COLUMNS.values() for field in columns),
    *(spec.id_field.lower() for spec in REGISTRY.entities),
    *(spec.label_field.lower() for spec in REGISTRY.entities),
    *(field.lower() for spec in REGISTRY.entities for field in spec.default_detail_fields),
    *(metric.lower() for metric in REGISTRY.metric_by_name.keys()),
    "period",
}


class SchemaParser:
    def __init__(self, ddl: str) -> None:
        self.tables: dict[str, set[str]] = self._parse_ddl(ddl)

    @staticmethod
    def _parse_ddl(ddl: str) -> dict[str, set[str]]:
        parsed: dict[str, set[str]] = {}
        pattern = re.compile(
            r"create\s+table\s+(?:if\s+not\s+exists\s+)?([a-zA-Z_][a-zA-Z0-9_]*)\s*\((.*?)\);",
            flags=re.IGNORECASE | re.DOTALL,
        )
        for table_name, body in pattern.findall(ddl or ""):
            columns: set[str] = set()
            for raw_line in body.splitlines():
                line = raw_line.strip().strip(",")
                if not line:
                    continue
                first = line.split()[0].strip('"`[]').lower()
                if first in {"primary", "foreign", "unique", "constraint", "check", "key"}:
                    continue
                if re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", first):
                    columns.add(first)
            parsed[table_name.lower()] = columns
        return parsed

    def validate_reference(self, table: str, column: str) -> bool:
        return column.lower() in self.tables.get(table.lower(), set())


SCHEMA_PARSER = SchemaParser(SCHEMA_DDL)


@lru_cache(maxsize=8)
def _template_validation_sets(template: str) -> tuple[dict[str, frozenset[str]], frozenset[str]]:
    """Column map + known field names scoped to ``template``.

    The heavy baseline (SCHEMA_COLUMNS / KNOWN_FIELD_NAMES, incl. app-tier and
    entity/metric names) is unioned with the template's own schema.sql columns
    so non-heavy *bare* column references (e.g. ``SELECT product_id``) validate
    correctly instead of being false-rejected by the heavy-only validator.
    Heavy_industry is unchanged (its DDL == the heavy baseline).
    """
    try:
        ddl = load_template_schema_ddl(template) if template else SCHEMA_DDL
    except Exception:
        ddl = SCHEMA_DDL
    tmpl_tables = SchemaParser(ddl).tables
    cols_by_table: dict[str, set[str]] = {t: set(c) for t, c in SCHEMA_COLUMNS.items()}
    for table, cols in tmpl_tables.items():
        cols_by_table.setdefault(table, set()).update(cols)
    known: set[str] = set(KNOWN_FIELD_NAMES)
    for cols in tmpl_tables.values():
        known.update(col.lower() for col in cols)
    return {t: frozenset(c) for t, c in cols_by_table.items()}, frozenset(known)


def _current_validation_sets() -> tuple[dict[str, frozenset[str]], frozenset[str]]:
    try:
        return _template_validation_sets(get_current_org_template())
    except Exception:
        return _template_validation_sets("heavy_industry")


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, tuple):
        return [_json_safe(item) for item in value]
    return value

RBAC_SCOPE_FIELDS = {
    "business_unit": "business_unit_id",
    "customer": "customer_id",
    "project": "project_id",
}


def _sql_literal(value: Any) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _rbac_conditions_for_policy(sql: str, policy: dict[str, list[str]]) -> tuple[list[str], list[dict[str, Any]]]:
    aliases = _extract_table_aliases(sql)
    conditions: list[str] = []
    applied: list[dict[str, Any]] = []

    for scope_type, field_name in RBAC_SCOPE_FIELDS.items():
        values = [str(v).strip() for v in policy.get(scope_type, []) if str(v).strip()]
        if not values:
            continue

        qualified_fields: list[str] = []
        for alias, table in aliases.items():
            if field_name in SCHEMA_COLUMNS.get(table, set()):
                qualified_fields.append(f"{alias}.{field_name}")

        if not qualified_fields and re.search(rf"\b{re.escape(field_name)}\b", sql, flags=re.IGNORECASE):
            qualified_fields.append(field_name)

        if not qualified_fields:
            continue

        value_list = ", ".join(_sql_literal(v) for v in sorted(set(values)))
        per_scope = " OR ".join(f"{field} IN ({value_list})" for field in sorted(set(qualified_fields)))
        conditions.append(f"({per_scope})")
        applied.append(
            {
                "scope_type": scope_type,
                "field": field_name,
                "value_count": len(set(values)),
                "targets": sorted(set(qualified_fields)),
            }
        )

    return conditions, applied


def _apply_row_level_filters(sql: str, access_context: dict[str, Any] | None) -> tuple[str, list[dict[str, Any]]]:
    if not access_context or not access_context.get("rbac_enabled"):
        return sql, []

    policy = access_context.get("policy") if isinstance(access_context.get("policy"), dict) else {}
    if not any(policy.get(scope_type) for scope_type in RBAC_SCOPE_FIELDS):
        return _inject_where_condition(sql, "1 = 0"), [
            {
                "scope_type": "none",
                "field": None,
                "value_count": 0,
                "targets": [],
                "deny_all": True,
            }
        ]

    conditions, applied = _rbac_conditions_for_policy(sql, policy)
    if not conditions:
        return _inject_where_condition(sql, "1 = 0"), [
            {
                "scope_type": "unmatched_policy",
                "field": None,
                "value_count": 0,
                "targets": [],
                "deny_all": True,
            }
        ]

    filtered_sql = sql
    for condition in conditions:
        filtered_sql = _inject_where_condition(filtered_sql, condition)
    return filtered_sql, applied


def _planner_confidence(plan: QueryPlan, question: str) -> float:
    confidence = 0.55
    if plan.strategy == "deterministic":
        confidence += 0.18
    if plan.intent != "generic":
        confidence += 0.08
    if plan.kpis:
        confidence += 0.08
    if plan.dimensions:
        confidence += 0.06
    if plan.hard_reasoning:
        confidence -= 0.08
    if str(plan.rationale or "").startswith("heuristic"):
        confidence += 0.04
    if len(str(question or "").split()) <= 8:
        confidence += 0.03
    return round(max(0.0, min(0.99, confidence)), 3)


def _decision_metadata(plan: QueryPlan, question: str) -> dict[str, Any]:
    confidence = _planner_confidence(plan, question)
    metric = plan.ranking_metric or (plan.kpis[0] if plan.kpis else "")
    dimension = plan.dimensions[0] if plan.dimensions else ""
    options = [item for item in [metric, dimension, plan.intent] if item]

    if confidence >= settings.DECISION_AUTO_CONFIDENCE:
        mode = "auto"
        explanation = ""
    elif confidence >= settings.DECISION_CLARIFY_CONFIDENCE:
        mode = "auto_with_explain"
        explanation = (
            "ORCA đã chọn cách phân tích phù hợp nhất với dữ liệu hiện có. "
            "Bạn có thể hỏi nối tiếp để lọc theo tiêu chí cụ thể (thời gian, đơn vị, nhóm, trạng thái...)."
        )
    else:
        mode = "clarification"
        explanation = "Câu hỏi chưa đủ rõ để chọn metric/dimension chắc chắn."

    return {
        "mode": mode,
        "confidence": confidence,
        "explanation": explanation,
        "options": list(dict.fromkeys(options))[:3],
    }


def _retrieve_few_shot_examples(db_path: str, question: str, required_tables: list[str]) -> list[dict[str, Any]]:
    if not settings.ENABLE_FEWSHOT_RETRIEVAL:
        return []
    if str(settings.LEARNING_STORE or "").strip().lower() == "postgres":
        try:
            return retrieve_few_shots_postgres(question=question, required_tables=required_tables)
        except Exception:
            return []
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            ensure_learning_tables(conn)
            return retrieve_few_shots(conn, question=question, required_tables=required_tables)
        finally:
            conn.close()
    except Exception:
        return []


def _semantic_schema_version() -> str:
    return "semantic-sql-v1"


def _lookup_semantic_sql(db_path: str, question: str, required_tables: list[str]) -> dict[str, Any] | None:
    if not settings.ENABLE_SEMANTIC_SQL_CACHE:
        return None
    if str(settings.LEARNING_STORE or "").strip().lower() == "postgres":
        try:
            return lookup_semantic_sql_cache_postgres(
                question=question,
                required_tables=required_tables,
                schema_version=_semantic_schema_version(),
            )
        except Exception:
            return None
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            ensure_learning_tables(conn)
            hit = lookup_semantic_sql_cache(
                conn,
                question=question,
                required_tables=required_tables,
                schema_version=_semantic_schema_version(),
            )
            conn.commit()
            return hit
        finally:
            conn.close()
    except Exception:
        return None


def _store_semantic_sql(db_path: str, question: str, sql: str, tables_used: list[str]) -> None:
    if not settings.ENABLE_SEMANTIC_SQL_CACHE:
        return
    if str(settings.LEARNING_STORE or "").strip().lower() == "postgres":
        try:
            upsert_semantic_sql_cache_postgres(
                question=question,
                sql=sql,
                tables_used=json.dumps(tables_used or [], ensure_ascii=False),
                schema_version=_semantic_schema_version(),
            )
        except Exception:
            return
        return
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            ensure_learning_tables(conn)
            upsert_semantic_sql_cache(
                conn,
                question=question,
                sql=sql,
                tables_used=json.dumps(tables_used or [], ensure_ascii=False),
                schema_version=_semantic_schema_version(),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        return

def extract_tables(sql: str) -> list[str]:
    tables = re.findall(r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*)", sql, flags=re.IGNORECASE)
    return sorted({t.lower() for t in tables})


@lru_cache(maxsize=1)
def _heavy_only_tables() -> frozenset[str]:
    """Tables that exist ONLY in the heavy_industry schema (absent from every pilot
    template). A non-heavy tenant whose SQL references one of these has leaked into
    heavy-land — the "heavy-first default not template-scoped" bug class
    (docs/audit/heavy-first-default-class-2026-06-14.md). Used for observability only.

    Note: derived from each template's OWN schema.sql, NOT _template_validation_sets
    (which unions the heavy baseline and would wrongly report heavy tables as shared).
    """
    def _tables(template: str) -> set[str]:
        try:
            return {name.lower() for name in SchemaParser(load_template_schema_ddl(template)).tables}
        except Exception:
            return set()

    heavy = _tables("heavy_industry")
    nonheavy: set[str] = set()
    for template in ("commerce_logistics", "real_estate_services", "mechanical_manufacturing"):
        nonheavy |= _tables(template)
    return frozenset(heavy - nonheavy)


def detect_heavy_leak(sql: str, template: str) -> list[str]:
    """Return the heavy-only tables a non-heavy tenant's SQL references (empty = clean).

    Static check (no execution). heavy_industry tenants always return [] — they own the
    tables. The amplifier gate (G) PREVENTS the known path that produced these; this
    DETECTS any residual/unknown path, incl. on prod imported data that fixtures can't
    reproduce (the #6/#7 blind spot).
    """
    if not sql or (template or "").strip().lower() == "heavy_industry":
        return []
    used = set(extract_tables(sql))
    return sorted(used & _heavy_only_tables())


def _warn_if_heavy_leak(sql: str) -> None:
    """Loud (log + Sentry) when a non-heavy tenant's SQL touches a heavy-only table.
    Observability only — must NEVER raise into the query path. PII-safe: logs the org
    id, template, leaked table names and a sql hash, never the SQL text or row values.
    """
    try:
        template = get_current_org_template()
        leaked = detect_heavy_leak(sql, template)
        if not leaked:
            return
        from request_context import get_current_org_id
        org_id = get_current_org_id() or "?"
        sql_hash = hashlib.sha1((sql or "").encode("utf-8")).hexdigest()[:12]
        logger.warning(
            "heavy_leak: org=%s template=%s tables=%s sql_hash=%s",
            org_id, template, ",".join(leaked), sql_hash,
        )
        try:
            import sentry_sdk
            # level="error" → Sentry priority "high" → fires the existing high-priority
            # alert rule (a "warning" lands as "medium" and pages no one). A heavy-only
            # table reaching a non-heavy tenant is a should-never-happen correctness leak,
            # so it is page-worthy. capture_event does NOT raise — the never-raise
            # contract above is preserved. Tags let an alert rule match precisely.
            # See docs/runbook/sentry-failloud-net.md.
            sentry_sdk.capture_event(
                {
                    "level": "error",
                    "message": f"heavy_leak template={template} tables={','.join(leaked)}",
                    "tags": {"alert_class": "heavy_leak", "template": template},
                }
            )
        except Exception:
            pass
    except Exception:
        # Detection must never break the query path.
        pass


def _warn_if_heavy_leak_at_plan_time(required_tables: list[str]) -> None:
    """Loud (log + Sentry) when a non-heavy tenant's PLAN resolves a heavy-only
    table before any SQL is generated or executed.

    F5 (dev brief 2026-07-11): `_warn_if_heavy_leak` only inspects *executed* SQL,
    so a profile-resolution failure (e.g. a heavy-only metric like
    asset_downtime_hours resolving `_required_tables_for_plan` to
    fact_asset_utilization/dim_asset for a mechanical tenant) raised in
    `validate_sql_or_raise` before this net's SQL-based check ever ran — the leak
    was invisible to the existing fail-loud net. Same never-raise, log+Sentry
    contract as `_warn_if_heavy_leak`; call this right after
    `_required_tables_for_plan` resolves, before SQL generation.
    """
    try:
        template = get_current_org_template()
        if (template or "").strip().lower() == "heavy_industry":
            return
        leaked = sorted(set(required_tables) & _heavy_only_tables())
        if not leaked:
            return
        from request_context import get_current_org_id
        org_id = get_current_org_id() or "?"
        logger.warning(
            "heavy_leak_plan_time: org=%s template=%s tables=%s",
            org_id, template, ",".join(leaked),
        )
        try:
            import sentry_sdk
            sentry_sdk.capture_event(
                {
                    "level": "error",
                    "message": f"heavy_leak_plan_time template={template} tables={','.join(leaked)}",
                    "tags": {"alert_class": "heavy_leak_plan_time", "template": template},
                }
            )
        except Exception:
            pass
    except Exception:
        # Detection must never break the query path.
        pass


def _warn_if_deterministic_builder_failed(sql: str, error: Exception) -> None:
    """Loud (log + Sentry) when a DETERMINISTIC builder's SQL raised a schema/dialect
    error at execution and the pipeline silently fell back to the LLM path.

    A deterministic builder is supposed to emit dialect-safe SQL for BOTH SQLite and
    Postgres, so a runtime schema-mismatch is a should-never-happen reliability leak —
    the #4 (DIO ORDER-BY alias) class: SQLite-valid / Postgres-invalid SQL that passed a
    string-assertion test, failed at PG plan time, and degraded to the LLM path with only
    a buried `schema_mismatch` in correction_reasons. The CI PG-exec sweep
    (test_nonheavy_deterministic_builders_run_on_postgres) catches fixture-detectable
    instances pre-merge; this catches the rest on prod imported data that fixtures can't
    reproduce. May also signal tenant-schema drift (a builder assuming a column the
    tenant's import lacks) — either way it is worth investigating.

    Observability only — the caller's LLM fallback is unchanged; this NEVER raises.
    PII-safe: logs template, org id, a sql hash and the (schema-only) error text — never
    the SQL text or row values. Symmetric with `_warn_if_heavy_leak`.
    See docs/runbook/sentry-failloud-net.md.
    """
    try:
        template = get_current_org_template()
        from request_context import get_current_org_id
        org_id = get_current_org_id() or "?"
        sql_hash = hashlib.sha1((sql or "").encode("utf-8")).hexdigest()[:12]
        logger.warning(
            "deterministic_builder_failed: org=%s template=%s sql_hash=%s error=%s",
            org_id, template, sql_hash, str(error)[:300],
        )
        try:
            import sentry_sdk
            # level="error" → Sentry priority "high" → fires the existing high-priority
            # alert rule (mirrors heavy_leak). A deterministic builder emitting invalid
            # SQL is page-worthy: it means a "reliable" path is silently degrading.
            sentry_sdk.capture_event(
                {
                    "level": "error",
                    "message": f"deterministic_builder_failed template={template}",
                    "tags": {"alert_class": "deterministic_builder_failed", "template": template},
                }
            )
        except Exception:
            pass
    except Exception:
        # Detection must never break the query path.
        pass


def _clamp_oee_rows(rows: list[dict[str, Any]], columns: list[str], plan: QueryPlan | None) -> list[dict[str, Any]]:
    """Hard guard: OEE must stay within [0,1] regardless of which SQL path produced it."""
    if "oee" not in columns:
        return rows
    clamped = rows
    mutated = False
    out_of_range: list[float] = []
    for index, row in enumerate(rows):
        value = row.get("oee")
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            continue
        numeric = float(value)
        if 0.0 <= numeric <= 1.05:
            continue
        bounded = min(max(numeric, 0.0), 1.0)
        if not mutated:
            clamped = [dict(item) for item in rows]
            mutated = True
        clamped[index]["oee"] = bounded
        out_of_range.append(numeric)
    if not mutated:
        return rows
    try:
        org_id = "?"
        try:
            from request_context import get_current_org_id

            org_id = get_current_org_id() or "?"
        except Exception:
            pass
        logger.warning(
            "oee_out_of_range: org=%s values=%s rationale=%s",
            org_id,
            ",".join(f"{value:.4f}" for value in out_of_range[:5]),
            str(getattr(plan, "rationale", "") or ""),
        )
        try:
            import sentry_sdk

            sentry_sdk.capture_event(
                {
                    "level": "error",
                    "message": "oee_out_of_range_clamped",
                    "tags": {"alert_class": "oee_out_of_range"},
                    "extra": {
                        "values": out_of_range[:10],
                        "kpis": list(getattr(plan, "kpis", []) or []),
                        "rationale": str(getattr(plan, "rationale", "") or ""),
                    },
                }
            )
        except Exception:
            pass
    except Exception:
        pass
    return clamped


def _extract_subquery_aliases(sql: str) -> set[str]:
    aliases: set[str] = set()
    pattern = re.compile(r"\b(?:from|join)\s*\([^\)]*\)\s*(?:as\s+)?([a-zA-Z_][a-zA-Z0-9_]*)", flags=re.IGNORECASE)
    for match in pattern.findall(sql):
        aliases.add(match.lower())
    return aliases


def _extract_cte_names(sql: str) -> set[str]:
    names = {
        m.lower()
        for m in re.findall(r"\bwith\s+([a-zA-Z_][a-zA-Z0-9_]*)\s+as\s*\(", sql, flags=re.IGNORECASE)
    }
    names |= {
        m.lower()
        for m in re.findall(r",\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+as\s*\(", sql, flags=re.IGNORECASE)
    }
    return names


def _extract_table_aliases(sql: str) -> dict[str, str]:
    aliases: dict[str, str] = {}
    pattern = re.compile(
        r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:as\s+)?([a-zA-Z_][a-zA-Z0-9_]*)?",
        flags=re.IGNORECASE,
    )
    for table_name, alias_name in pattern.findall(sql):
        table = table_name.lower()
        aliases[table] = table
        alias = (alias_name or "").lower()
        if alias and alias not in SQL_RESERVED_KEYWORDS:
            aliases[alias] = table
    return aliases


def _parse_temporal_hint(question: str) -> dict[str, int] | None:
    raw = str(question or "")
    normalized = normalize_text(raw)
    now = datetime.now()
    current_year_marker = bool(re.search(r"(năm\s*nay|nam\s*nay|current\s*year)", raw, flags=re.IGNORECASE))

    quarter_match = re.search(r"(?:quy|quý|q)\s*([1-4])(?:\s*(?:nam|năm)?\s*(20\d{2}))?", raw, flags=re.IGNORECASE)
    if not quarter_match:
        quarter_match = re.search(r"(?:quy|q)\s*([1-4])(?:\s*(20\d{2}))?", normalized, flags=re.IGNORECASE)
    if quarter_match:
        quarter = int(quarter_match.group(1))
        explicit_year = bool(quarter_match.group(2))
        hint = {"year": int(quarter_match.group(2)) if explicit_year else now.year, "quarter": quarter}
        if not explicit_year or current_year_marker:
            hint["_relative_year"] = 1
        return hint

    month_match = re.search(r"(?:thang|tháng|month)\s*(1[0-2]|[1-9])(?:\s*(?:nam|năm)?\s*(20\d{2}))?", raw, flags=re.IGNORECASE)
    if not month_match:
        month_match = re.search(r"(?:thang|month)\s*(1[0-2]|[1-9])(?:\s*(20\d{2}))?", normalized, flags=re.IGNORECASE)
    if month_match:
        month = int(month_match.group(1))
        explicit_year = bool(month_match.group(2))
        hint = {"year": int(month_match.group(2)) if explicit_year else now.year, "month": month}
        if not explicit_year or current_year_marker:
            hint["_relative_year"] = 1
        return hint

    year_match = re.search(r"\b(20\d{2})\b", raw)
    if year_match:
        return {"year": int(year_match.group(1))}

    if re.search(r"(năm\s*nay|nam\s*nay|current\s*year)", raw, flags=re.IGNORECASE):
        return {"year": now.year, "_relative_year": 1}
    if re.search(r"(quý\s*này|quy\s*nay|current\s*quarter)", raw, flags=re.IGNORECASE):
        quarter = ((now.month - 1) // 3) + 1
        return {"year": now.year, "quarter": quarter, "_relative_year": 1, "_relative_quarter": 1}
    if re.search(r"(tháng\s*này|thang\s*nay|current\s*month)", raw, flags=re.IGNORECASE):
        return {"year": now.year, "month": now.month, "_relative_year": 1, "_relative_month": 1}
    return None


def _is_temporal_refinement_followup(question: str) -> bool:
    text = normalize_text(question)
    return bool(
        re.search(
            r"(chi\s*tinh\s*trong\s*(nam|quy|thang)\s*(gan\s*nhat|moi\s*nhat)|"
            r"trong\s*(nam|quy|thang)\s*(gan\s*nhat|moi\s*nhat)|"
            r"\b(nam|quy|thang)\s*(gan\s*nhat|moi\s*nhat)\b|"
            r"\b(nam|quy|thang)\s*nay\b|latest\s*(year|quarter|month)|current\s*(year|quarter|month))",
            text,
            flags=re.IGNORECASE,
        )
    )


def _temporal_exprs(date_expr: str, dialect: str) -> tuple[str, str, str]:
    if dialect == "postgres":
        return (
            f"to_char(({date_expr})::date, 'YYYY')",
            f"EXTRACT(QUARTER FROM ({date_expr})::date)::int",
            f"EXTRACT(MONTH FROM ({date_expr})::date)::int",
        )
    return (
        f"strftime('%Y', {date_expr})",
        f"((cast(strftime('%m', {date_expr}) as integer) - 1) / 3 + 1)",
        f"cast(strftime('%m', {date_expr}) as integer)",
    )


def _temporal_condition_for_expr(date_expr: str, hint: dict[str, int], dialect: str) -> str | None:
    year = hint.get("year")
    quarter = hint.get("quarter")
    month = hint.get("month")
    year_expr, quarter_expr, month_expr = _temporal_exprs(date_expr, dialect)

    if year and quarter:
        return f"{year_expr} = '{year:04d}' AND {quarter_expr} = {quarter}"
    if year and month:
        return f"{year_expr} = '{year:04d}' AND {month_expr} = {month}"
    if year:
        return f"{year_expr} = '{year:04d}'"
    return None


def _latest_temporal_condition(
    date_expr: str,
    hint: dict[str, int],
    *,
    source_table: str,
    date_field: str,
    dialect: str,
) -> str | None:
    if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", source_table or ""):
        return None
    if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", date_field or ""):
        return None

    table_date_expr = date_field
    year_expr, quarter_expr, month_expr = _temporal_exprs(date_expr, dialect)
    table_year_expr, table_quarter_expr, table_month_expr = _temporal_exprs(table_date_expr, dialect)
    quarter = hint.get("quarter")
    month = hint.get("month")

    if month:
        if hint.get("_relative_month"):
            if dialect == "postgres":
                latest_period = f"(SELECT to_char(MAX(({table_date_expr})::date), 'YYYY-MM') FROM {source_table})"
                return f"to_char(({date_expr})::date, 'YYYY-MM') = {latest_period}"
            latest_period = f"(SELECT strftime('%Y-%m', MAX({table_date_expr})) FROM {source_table})"
            return f"strftime('%Y-%m', {date_expr}) = {latest_period}"
        return (
            f"{month_expr} = {month} AND {year_expr} = "
            f"(SELECT MAX({table_year_expr}) FROM {source_table} WHERE {table_month_expr} = {month})"
        )

    if quarter:
        if hint.get("_relative_quarter"):
            if dialect == "postgres":
                latest_year = f"(SELECT to_char(MAX(({table_date_expr})::date), 'YYYY') FROM {source_table})"
                latest_quarter = f"(SELECT EXTRACT(QUARTER FROM MAX(({table_date_expr})::date))::int FROM {source_table})"
            else:
                latest_year = f"(SELECT strftime('%Y', MAX({table_date_expr})) FROM {source_table})"
                latest_quarter = f"(SELECT ((cast(strftime('%m', MAX({table_date_expr})) as integer) - 1) / 3 + 1) FROM {source_table})"
            return f"{year_expr} = {latest_year} AND {quarter_expr} = {latest_quarter}"
        return (
            f"{quarter_expr} = {quarter} AND {year_expr} = "
            f"(SELECT MAX({table_year_expr}) FROM {source_table} WHERE {table_quarter_expr} = {quarter})"
        )

    return f"{year_expr} = (SELECT MAX({table_year_expr}) FROM {source_table})"


def _build_temporal_sql_clause(
    date_expr: str,
    hint: dict[str, int],
    *,
    source_table: str | None = None,
    date_field: str | None = None,
) -> str | None:
    from sql_dialect import current_dialect

    dialect = current_dialect()
    current_clause = _temporal_condition_for_expr(date_expr, hint, dialect)
    if not current_clause:
        return None

    is_relative = bool(
        hint.get("_relative_year") or hint.get("_relative_quarter") or hint.get("_relative_month")
    )
    if not is_relative or not source_table or not date_field:
        return current_clause

    table_current_clause = _temporal_condition_for_expr(date_field, hint, dialect)
    latest_clause = _latest_temporal_condition(
        date_expr,
        hint,
        source_table=source_table,
        date_field=date_field,
        dialect=dialect,
    )
    if not table_current_clause or not latest_clause:
        return current_clause

    return (
        f"({current_clause} OR (NOT EXISTS (SELECT 1 FROM {source_table} "
        f"WHERE {table_current_clause}) AND {latest_clause}))"
    )


def _inject_where_condition(sql: str, condition: str) -> str:
    lowered = sql.lower()
    if condition.lower() in lowered:
        return sql

    markers = [
        match.start()
        for match in re.finditer(r"\b(group\s+by|order\s+by|limit)\b", lowered, flags=re.IGNORECASE)
    ]
    insert_at = min(markers) if markers else len(sql)

    head = sql[:insert_at].rstrip()
    tail = sql[insert_at:]
    if re.search(r"\bwhere\b", head, flags=re.IGNORECASE):
        head = f"{head} AND {condition}"
    else:
        head = f"{head} WHERE {condition}"
    separator = "\n" if tail and re.match(r"(?i)(group\s+by|order\s+by|limit)\b", tail) else ""
    return f"{head}{separator}{tail}"


def _apply_compiler_temporal_filter(question: str, planner: QueryPlan, sql: str) -> str:
    if str(getattr(planner, "rationale", "")).strip().lower() in {"heuristic-demo-q6", "heuristic-demo-q7", "heuristic-demo-q8", "heuristic-demo-q9"}:
        return sql

    hint = _parse_temporal_hint(question)
    if not hint:
        return sql

    source_table: str | None = None
    date_field: str | None = None
    if planner.intent in STRICT_SCHEMA_INTENTS:
        metric_name = (planner.ranking_metric or (planner.kpis[0] if planner.kpis else "")).strip().lower()
        spec = REGISTRY.metric_by_name.get(metric_name)
        if not spec or not spec.date_field:
            return sql
        sql_lower = sql.lower()
        if not re.search(rf"\b(from|join)\s+{re.escape(spec.source_table.lower())}\b", sql_lower):
            return sql
        alias_map = _extract_table_aliases(sql)
        source_alias = spec.source_table
        for alias, table_name in alias_map.items():
            if table_name == spec.source_table and alias != spec.source_table:
                source_alias = alias
                break
        source_table = spec.source_table
        date_field = spec.date_field
        date_expr = f"{source_alias}.{spec.date_field}"
    else:
        # Q1/Q6 fix: apply temporal filter for project/customer/contract intents
        sql_lower = sql.lower()
        alias_map = _extract_table_aliases(sql)
        if "fact_project_finance" in sql_lower:
            fpf_alias = next(
                (a for a, t in alias_map.items() if t == "fact_project_finance" and a != "fact_project_finance"),
                "f",
            )
            source_table = "fact_project_finance"
            date_field = "date"
            date_expr = f"{fpf_alias}.date"
        elif "fact_contract_billing" in sql_lower:
            fcb_alias = next(
                (a for a, t in alias_map.items() if t == "fact_contract_billing" and a != "fact_contract_billing"),
                "b",
            )
            source_table = "fact_contract_billing"
            date_field = "billing_date"
            date_expr = f"{fcb_alias}.billing_date"
        else:
            return sql

    temporal_clause = _build_temporal_sql_clause(
        date_expr,
        hint,
        source_table=source_table,
        date_field=date_field,
    )
    if not temporal_clause:
        return sql

    return _inject_where_condition(sql, temporal_clause)


def _split_select_items(select_clause: str) -> list[str]:
    items: list[str] = []
    current: list[str] = []
    depth = 0
    for ch in select_clause:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            item = "".join(current).strip()
            if item:
                items.append(item)
            current = []
            continue
        current.append(ch)
    last = "".join(current).strip()
    if last:
        items.append(last)
    return items


def _extract_select_clause(sql: str) -> str:
    lowered = sql.lower()

    def _keyword_at(index: int, keyword: str) -> bool:
        if not lowered.startswith(keyword, index):
            return False
        before = lowered[index - 1] if index > 0 else " "
        after_index = index + len(keyword)
        after = lowered[after_index] if after_index < len(lowered) else " "
        return not (before.isalnum() or before == "_") and not (after.isalnum() or after == "_")

    depth = 0
    select_idx: int | None = None
    for index, ch in enumerate(sql):
        if ch == "(":
            depth += 1
            continue
        if ch == ")":
            depth = max(0, depth - 1)
            continue
        if depth == 0 and _keyword_at(index, "select"):
            select_idx = index
            break

    if select_idx is None:
        return ""

    depth = 0
    start = select_idx + len("select")
    for index in range(start, len(sql)):
        ch = sql[index]
        if ch == "(":
            depth += 1
            continue
        if ch == ")":
            depth = max(0, depth - 1)
            continue
        if depth == 0 and _keyword_at(index, "from"):
            return sql[start:index].strip()
    return ""


def _validate_sql_column_references(sql: str, *, cte_names: set[str] | None = None) -> None:
    aliases = _extract_table_aliases(sql)
    subquery_aliases = _extract_subquery_aliases(sql)
    cte_aliases = {name.lower() for name in (cte_names or set())}
    schema_columns, known_field_names = _current_validation_sets()

    for alias_name, column_name in re.findall(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\.([a-zA-Z_][a-zA-Z0-9_]*)\b", sql):
        alias = alias_name.lower()
        column = column_name.lower()

        if column == "*" or alias in subquery_aliases:
            continue

        resolved_table = aliases.get(alias)
        if not resolved_table:
            if alias in cte_aliases:
                continue
            if alias in schema_columns:
                resolved_table = alias
            else:
                continue

        if resolved_table in cte_aliases:
            continue

        table_columns = schema_columns.get(resolved_table, frozenset())
        if table_columns and column not in table_columns:
            raise ValueError(f"Unknown column reference: {alias_name}.{column_name}")

    select_clause = _extract_select_clause(sql)
    if not select_clause:
        return

    referenced_tables = {table for table in aliases.values() if table in schema_columns}
    for item in _split_select_items(select_clause):
        raw = item.strip()
        if not raw or raw == "*" or "." in raw:
            continue

        candidate = re.sub(r"\s+as\s+[a-zA-Z_][a-zA-Z0-9_]*$", "", raw, flags=re.IGNORECASE).strip()
        if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", candidate):
            continue

        col = candidate.lower()
        if col in SQL_RESERVED_KEYWORDS or col in {"null", "true", "false"}:
            continue

        if col not in known_field_names and not re.search(rf"\bas\s+{re.escape(candidate)}\b", sql, flags=re.IGNORECASE):
            raise ValueError(f"Unknown selected column: {candidate}")

        if referenced_tables and any(col in schema_columns.get(table, frozenset()) for table in referenced_tables):
            continue

        # Allow aggregate aliases or computed labels projected as bare identifiers.
        if re.search(rf"\bas\s+{re.escape(candidate)}\b", sql, flags=re.IGNORECASE):
            continue

        raise ValueError(f"Unknown selected column: {candidate}")


def _window_alias_filter_error(sql: str, raw_message: str) -> str | None:
    lowered_message = raw_message.lower()
    if "misuse of aliased window function" in lowered_message or "window functions are not allowed in where" in lowered_message:
        return (
            "SQL không tương thích cú pháp runtime: "
            f"{raw_message}. Không dùng alias của window function trực tiếp trong WHERE; "
            "hãy bọc bằng CTE/subquery rồi lọc ở SELECT ngoài."
        )

    aliases = {
        alias.lower()
        for alias in re.findall(
            r"\bover\s*\([^)]*\)\s+as\s+([a-zA-Z_][a-zA-Z0-9_]*)\b",
            sql,
            flags=re.IGNORECASE,
        )
    }
    if not aliases:
        return None

    missing_alias_match = re.search(
        r'column\s+"?([a-zA-Z_][a-zA-Z0-9_]*)"?\s+does not exist',
        raw_message,
        flags=re.IGNORECASE,
    )
    if not missing_alias_match:
        return None

    missing_alias = str(missing_alias_match.group(1) or "").strip().lower()
    if missing_alias not in aliases:
        return None
    if not re.search(rf"\bwhere\b[\s\S]*\b{re.escape(missing_alias)}\b", sql, flags=re.IGNORECASE):
        return None

    return (
        "SQL không tương thích cú pháp runtime: "
        f"{raw_message}. Không dùng alias của window function trực tiếp trong WHERE; "
        "hãy bọc bằng CTE/subquery rồi lọc ở SELECT ngoài."
    )


def validate_sql_or_raise(sql: str, strategy: str | None = None) -> str:
    cleaned = sql.strip()
    if not cleaned:
        raise ValueError("Model returned empty SQL")

    if "```" in cleaned:
        cleaned = cleaned.replace("```sql", "").replace("```", "").strip()

    if "--" in cleaned or "/*" in cleaned or "*/" in cleaned:
        raise ValueError("SQL comments are not allowed")

    has_trailing_semicolon = cleaned.endswith(";")
    sql_no_trailing = cleaned[:-1].strip() if has_trailing_semicolon else cleaned
    if ";" in sql_no_trailing:
        raise ValueError("Only one SQL statement is allowed")

    if not re.match(r"^(select|with)\b", sql_no_trailing, flags=re.IGNORECASE):
        raise ValueError("Only SELECT queries are allowed")

    forbidden_tokens = [
        "insert", "update", "delete", "drop", "create", "alter", "replace",
        "truncate", "pragma", "attach", "detach", "vacuum", "reindex"
    ]
    for token in forbidden_tokens:
        if re.search(rf"\b{token}\b", sql_no_trailing, flags=re.IGNORECASE):
            raise ValueError("Forbidden SQL operation detected")

    used_tables = extract_tables(sql_no_trailing)
    # CTE names defined in WITH clauses are virtual and must be excluded from the
    # real-table allowlist check (they never map to a physical table).
    raw_cte_names = _extract_cte_names(sql_no_trailing)
    physical_tables = {t.lower() for t in ALLOWED_TABLES}
    colliding_ctes = sorted(name for name in raw_cte_names if name in physical_tables)
    if colliding_ctes:
        raise ValueError(f"CTE alias collides with physical table name: {', '.join(colliding_ctes)}")
    cte_names = set(raw_cte_names)
    # Subquery aliases (FROM (...) alias) are also virtual
    cte_names |= {a.lower() for a in _extract_subquery_aliases(sql_no_trailing)}
    allowed = physical_tables | cte_names
    disallowed_tables = [t for t in used_tables if t not in allowed]
    if disallowed_tables:
        raise ValueError(f"Disallowed table access: {', '.join(disallowed_tables)}")

    _validate_sql_column_references(sql_no_trailing, cte_names=cte_names)

    # AST validation (strategy-scoped: enforce on llm path, shadow on deterministic)
    try:
        from sql_ast_validator import ast_validate_or_warn
        ast_error = ast_validate_or_warn(
            sql_no_trailing,
            strategy=strategy,
        )
        if ast_error:
            raise ValueError(ast_error)
    except ImportError:
        pass  # sqlglot not installed — skip gracefully
    except ValueError:
        raise  # re-raise validation errors from enforce mode

    if get_current_org_template() == "pmo_task_tracking":
        leaked = _pmo_heavy_aliases(sql_no_trailing)
        if leaked:
            raise ValueError(
                f"pmo_heavy_alias: {', '.join(leaked)} — dùng tên cột của fact_dtl_obt_task"
            )

    limit_match = re.search(r"\blimit\s+(\d+)\b", sql_no_trailing, flags=re.IGNORECASE)
    if limit_match:
        requested_limit = int(limit_match.group(1))
        if requested_limit > settings.MAX_RESULT_ROWS:
            # Hard cap: clamp to MAX_RESULT_ROWS instead of rejecting outright.
            # This prevents DoS from LLM-generated SQL with absurd LIMIT values
            # while still producing valid results.
            clamped = str(settings.MAX_RESULT_ROWS)
            sql_no_trailing = (
                sql_no_trailing[: limit_match.start()]
                + f"LIMIT {clamped}"
                + sql_no_trailing[limit_match.end():]
            )
        return sql_no_trailing

    final_sql = f"{sql_no_trailing} LIMIT {settings.MAX_RESULT_ROWS}"
    return final_sql


@lru_cache(maxsize=1)
def _pmo_heavy_alias_denylist() -> frozenset[str]:
    from planner_intent import KPI_KEYWORDS
    from semantic import _parse_schema_columns

    pmo_columns = set().union(*_parse_schema_columns(load_template_schema_ddl("pmo_task_tracking")).values())
    heavy_names = set(REGISTRY.dimension_to_entity_type) | set(KPI_KEYWORDS)
    return frozenset(heavy_names - pmo_columns - {
        "total_tasks", "overdue_ratio", "focus_task_ratio", "reported_task_ratio",
    })


def _pmo_heavy_aliases(sql: str) -> list[str]:
    aliases = {
        alias.lower()
        for alias in re.findall(r"\bAS\s+([a-zA-Z_][a-zA-Z0-9_]*)", sql, flags=re.IGNORECASE)
    }
    return sorted(aliases & _pmo_heavy_alias_denylist())

def normalize_text(value: str) -> str:
    cleaned = re.sub(r"[^\w\s]", " ", value.lower(), flags=re.UNICODE)
    return re.sub(r"\s+", " ", cleaned).strip()


def build_ngrams(tokens: list[str], max_n: int = 3) -> list[str]:
    chunks: list[str] = []
    seen: set[str] = set()
    upper_n = min(max_n, len(tokens))
    for n in range(upper_n, 0, -1):
        for i in range(len(tokens) - n + 1):
            phrase = " ".join(tokens[i:i + n]).strip()
            if phrase and phrase not in seen:
                seen.add(phrase)
                chunks.append(phrase)
    return chunks


def _detect_primary_dimension_intent(question: str) -> str | None:
    # These intents map to heavy_industry dimension tables (dim_customer,
    # dim_business_unit, …). PMO's flat task table has no matching entity path,
    # so only PMO bypasses this heavy intent detector. Other non-heavy templates
    # (especially the live mechanical pilot) keep their existing behavior.
    try:
        if get_current_org_template() == "pmo_task_tracking":
            return None
    except Exception:
        pass
    for intent in (
        "customer",
        "business_unit",
        "contract",
        "project",
        "asset",
        "vendor",
        "work_package",
        "employee",
        "service_type",
    ):
        if INTENT_KEYWORD_PATTERNS[intent].search(question):
            return intent
    return None


def _sql_matches_intent(sql: str, intent: str | None) -> bool:
    if not intent:
        return True

    sql_lower = sql.lower()
    if intent == "customer":
        return "dim_customer" in sql_lower or "customer_name" in sql_lower
    if intent == "contract":
        return "dim_contract" in sql_lower or "contract_name" in sql_lower
    if intent == "project":
        return "dim_project" in sql_lower or "project_name" in sql_lower
    if intent == "asset":
        return "dim_asset" in sql_lower or "asset_name" in sql_lower
    if intent == "vendor":
        return "dim_vendor" in sql_lower or "vendor_name" in sql_lower
    if intent == "work_package":
        return "dim_work_package" in sql_lower or "work_package_name" in sql_lower
    if intent == "employee":
        return "dim_employee" in sql_lower or "full_name" in sql_lower
    if intent == "business_unit":
        return "dim_business_unit" in sql_lower or "unit_name" in sql_lower
    if intent == "service_type":
        return "dim_service_type" in sql_lower or "service_name" in sql_lower
    return True


def _prepare_entities_for_prompt(
    entities: list[EntityResolution],
    question: str,
) -> list[EntityResolution]:
    question_lower = question.lower()

    filtered: list[EntityResolution] = []
    for entity in entities:
        raw_input = entity.raw_input.strip().lower()
        if entity.resolution_method == "alias":
            filtered.append(entity)
            continue

        # Skip noisy n-grams (too short or low-confidence fuzzy matches) before feeding the LLM.
        if entity.confidence < 0.86:
            continue
        if len(raw_input) < 4:
            continue
        if raw_input not in question_lower:
            continue
        filtered.append(entity)

    return filtered


def _sql_matches_followup_context(sql: str, conversation_context: dict[str, Any] | None) -> bool:
    if not conversation_context:
        return True

    if conversation_context.get("enforce_scope") is False:
        return True

    def _normalize_values(values: list[Any]) -> list[str]:
        out: list[str] = []
        for value in values[:30]:
            cleaned = str(value).strip().lower()
            if cleaned:
                out.append(cleaned)
        return out

    def _extract_scope_filter(scope_payload: dict[str, Any]) -> tuple[str, list[str]] | None:
        key_field = str(scope_payload.get("key_field", "")).strip().lower()
        values = scope_payload.get("scope_ids") or scope_payload.get("scope_values") or []
        if not key_field or not isinstance(values, list) or not values:
            return None
        normalized = _normalize_values(values)
        if not normalized:
            return None
        return key_field, normalized

    required_filters: list[tuple[str, list[str]]] = []
    resolved = conversation_context.get("resolved_reference") or {}

    if isinstance(resolved, dict) and resolved:
        operation = str(resolved.get("operation", "")).strip().lower()
        source_scope = resolved.get("source_scope") or {}
        anchor_scope = resolved.get("anchor_scope") or {}

        source_filter = _extract_scope_filter(source_scope if isinstance(source_scope, dict) else {})
        if source_filter:
            required_filters.append(source_filter)
        else:
            resolved_dimension = str(resolved.get("source_key_field", "")).strip().lower()
            resolved_values = resolved.get("source_values") or []
            if resolved_dimension and isinstance(resolved_values, list) and resolved_values:
                normalized = _normalize_values(resolved_values)
                if normalized:
                    required_filters.append((resolved_dimension, normalized))

        anchor_filter = _extract_scope_filter(anchor_scope if isinstance(anchor_scope, dict) else {})
        if anchor_filter and operation in {"", "relationship_lookup"}:
            required_filters.append(anchor_filter)

    if not required_filters:
        focus_dimension = str(conversation_context.get("focus_dimension", "")).strip().lower()
        focus_values = conversation_context.get("focus_values") or []
        if focus_dimension and isinstance(focus_values, list) and focus_values:
            normalized = _normalize_values(focus_values)
            if normalized:
                required_filters.append((focus_dimension, normalized))

    if not required_filters:
        return True

    def _extract_values_from_in_clause(sql_text: str, filter_field: str) -> set[str]:
        escaped_field = re.escape(filter_field)
        pattern = re.compile(
            rf"\b{escaped_field}\b\s+in\s*\(([^\)]*)\)",
            flags=re.IGNORECASE | re.DOTALL,
        )
        match = pattern.search(sql_text)
        if not match:
            return set()

        content = match.group(1)
        raw_tokens = [token.strip() for token in content.split(",") if token.strip()]
        normalized: set[str] = set()
        for token in raw_tokens:
            cleaned = token.strip().strip("'\"").strip().lower()
            if cleaned:
                normalized.add(cleaned)
        return normalized

    sql_lower = sql.lower()
    for filter_field, filter_values in required_filters:
        if filter_field not in sql_lower:
            return False

        if not filter_values:
            continue

        expected_values = [str(value).strip().lower() for value in filter_values if str(value).strip()]
        if not expected_values:
            continue

        in_clause_values = _extract_values_from_in_clause(sql_lower, filter_field)
        if in_clause_values:
            matched_count = sum(1 for value in expected_values if value in in_clause_values)
        else:
            matched_count = sum(1 for value in expected_values if value in sql_lower)

        expected_count = len(expected_values)
        if expected_count <= 15:
            if matched_count < expected_count:
                return False
            continue

        minimum_required = min(expected_count, max(10, int(expected_count * 0.6)))
        if matched_count < minimum_required:
            return False

    return True


def _extract_limit_value(sql: str) -> int | None:
    matches = re.findall(r"\blimit\s+(\d+)\b", sql, flags=re.IGNORECASE)
    if not matches:
        return None
    return int(matches[-1])


def _is_schema_mismatch_error(err: Exception) -> bool:
    message = str(err)
    return (
        "SQL không tương thích schema hiện tại" in message
        or "SQL không tương thích cú pháp SQLite runtime" in message
        or "SQL không hợp lệ hoặc lỗi SQLite runtime" in message
    )


def _extract_order_by_clause(sql: str) -> str:
    clauses = re.findall(r"\border\s+by\s+(.+?)(?:\blimit\b|$)", sql, flags=re.IGNORECASE | re.DOTALL)
    if not clauses:
        return ""
    return clauses[-1].strip().lower()


def _planner_profile_name(plan: QueryPlan) -> str:
    primary_kpi = plan.kpis[0] if plan.kpis else "revenue"
    return f"{plan.intent}:{plan.query_mode}:{plan.detail_level}:{primary_kpi}"


def _metric_alias_candidates(metric: str) -> set[str]:
    mapping = {
        "duration_vs_plan": {"duration_vs_plan", "duration_gap_months"},
        "project_progress": {"project_progress", "actual_progress_avg"},
        "project_value": {"project_value"},
        "contract_progress": {"contract_progress"},
        "billing_gap": {"billing_gap"},
        "revenue": {"revenue"},
        "profit": {"profit"},
        "cost": {"cost"},
        "margin": {"margin"},
        "earned_value": {"earned_value"},
        "spi": {"spi"},
        "procurement_value": {"procurement_value", "po_value"},
        "total_man_days": {"total_man_days", "man_days"},
        "asset_utilization_rate": {"asset_utilization_rate"},
        "asset_downtime_hours": {"asset_downtime_hours", "downtime_hours"},
        # mechanical_manufacturing metrics
        # sales_revenue maps only to revenue-shaped columns the sales builders
        # actually return — the over-broad set (qty_on_hand/oee/outstanding_amount
        # …) blinded the validator. Correct kpis[0] routing is handled upstream in
        # planner_intent, so each metric maps to its own builder's output columns.
        "sales_revenue": {"sales_revenue", "revenue", "order_count", "customer_count", "gross_profit", "gross_margin_pct", "total_qty"},
        "oee": {"oee", "yield_rate", "actual_qty"},
        "defect_rate": {"defect_rate_pct", "defect_qty", "defect_rate"},
        "defect_by_reason": {"defect_by_reason", "defect_qty", "defect_share_pct", "cumulative_share_pct", "reason_rank"},
        "production_yield": {"production_yield", "actual_qty", "yield_rate"},
        "downtime_hours_by_reason": {"downtime_hours", "incident_count", "duration_minutes"},
        "mtbf_hours": {"mtbf_hours", "runtime_hours", "unplanned_incident_count"},
        "mttr_hours": {"mttr_hours", "repair_hours", "unplanned_incident_count"},
        "inventory_on_hand_days": {"inventory_days", "inventory_on_hand_days", "qty_on_hand", "inventory_value", "qty_wip"},
        "wip_value": {"wip_value", "qty_wip"},
        "ar_days_outstanding": {"outstanding_amount", "max_days_outstanding", "days_outstanding"},
        "gross_margin_by_sku": {"gross_margin_pct", "gross_profit", "sales_revenue", "revenue"},
        "sales_by_customer": {"sales_revenue", "revenue", "order_count"},
        "sales_by_channel": {"sales_revenue", "revenue", "order_count"},
        "otd_pct": {"otd_pct", "on_time_delivery_pct", "on_time_order_count", "shipped_order_count"},
        "late_order_rate": {"late_order_rate", "late_order_count", "shipped_order_count"},
        "order_lead_time_days": {"order_lead_time_days", "lead_time_days", "avg_lead_time_days", "shipped_order_count"},
    }
    return mapping.get(metric, {metric})


def _payload_has_metric(metric: str, normalized_columns: set[str]) -> bool:
    aliases = _metric_alias_candidates(metric)
    if any(alias in normalized_columns for alias in aliases):
        return True
    # Time-sliced/delta demo and comparison payloads often expose a metric as
    # revenue_feb/revenue_mar/revenue_drop instead of a bare "revenue" column.
    return any(
        column.startswith(f"{alias}_") or column.endswith(f"_{alias}")
        for alias in aliases
        for column in normalized_columns
    )


def _collect_available_metric_candidates(columns: list[str]) -> list[str]:
    known_metrics = set(REGISTRY.metric_by_name.keys())
    available = [col.strip().lower() for col in columns if isinstance(col, str) and col.strip().lower() in known_metrics]
    return sorted(set(available))


def _build_missing_data_profile(plan: QueryPlan, columns: list[str], violations: list[str]) -> dict[str, Any] | None:
    metric = (plan.ranking_metric or (plan.kpis[0] if plan.kpis else "")).strip().lower()
    metric_alias_violations = [v for v in violations if "Thiếu metric" in v]
    if not metric_alias_violations or not metric:
        return None

    available_metrics = _collect_available_metric_candidates(columns)
    suggestions: list[str] = []
    if available_metrics:
        labels = field_labels(available_metrics)
        for metric_name in available_metrics[:3]:
            suggestions.append(f"Bạn có thể hỏi theo chỉ số '{labels.get(metric_name, metric_name)}'.")
    suggestions.append("Bạn có thể chỉ rõ kỳ thời gian hoặc thực thể cụ thể để hệ thống đối chiếu dữ liệu phù hợp hơn.")

    return {
        "mode": "missing_data",
        "requested_metric": metric,
        "missing_fields": sorted(_metric_alias_candidates(metric)),
        "available_fields": sorted({str(col).strip().lower() for col in columns if isinstance(col, str) and str(col).strip()}),
        "available_metrics": available_metrics,
        "suggested_questions": suggestions,
        "violations": violations,
    }


def _required_tables_for_plan(plan: QueryPlan) -> list[str]:
    tables: set[str] = set()
    intent = plan.intent
    metric = (plan.ranking_metric or (plan.kpis[0] if plan.kpis else "revenue")).strip().lower()
    is_detail = plan.detail_level == "detail" or plan.query_mode == "breakdown"
    # Use template-scoped metric names so non-heavy KPIs (e.g. sales_revenue) are
    # recognised as valid metrics and don't accidentally trigger the strict-schema branch.
    _eff_metrics = effective_metric_names()
    has_metric_kpi = any(str(k).strip().lower() in _eff_metrics for k in (plan.kpis or []))
    # REGISTRY is heavy_industry-scoped; requiring its entity tables on a non-heavy
    # tenant makes the plan-validation loop regenerate heavy SQL (resolved from the
    # shared `public` schema via search_path). Gate every REGISTRY-derived demand.
    is_heavy = get_current_org_template() == "heavy_industry"

    if is_heavy and is_detail and intent in STRICT_SCHEMA_INTENTS and not has_metric_kpi:
        entity_spec = REGISTRY.entity_by_type.get(intent)
        return [entity_spec.table] if entity_spec else []

    metric_table_map = {
        "earned_value": {"fact_work_progress", "dim_work_package"},
        "spi": {"fact_work_progress", "dim_work_package"},
        "procurement_value": {"fact_purchase_order", "dim_vendor", "dim_contract"},
        "total_man_days": {"fact_manpower", "dim_project", "dim_employee"},
        "asset_utilization_rate": {"fact_asset_utilization", "dim_asset"},
        "asset_downtime_hours": {"fact_asset_utilization", "dim_asset"},
    }

    if metric in metric_table_map:
        tables.update(metric_table_map[metric])

    # fact_project_finance is a heavy_industry-only table; don't require it for
    # other templates or the SQL validator will reject correct non-heavy SQL
    # (is_heavy is computed at the top of this function).
    if intent == "project":
        if is_heavy:
            tables.update({"dim_project", "fact_project_finance"})
            if is_detail or metric in {"project_value"}:
                tables.add("dim_contract")
    elif intent == "customer":
        tables.add("dim_customer")
        if is_heavy:
            if is_detail or metric in {"project_value", "revenue", "cost", "profit", "margin"}:
                tables.add("dim_contract")
            if is_detail or metric in {"revenue", "cost", "profit", "margin", "project_progress", "duration_vs_plan"}:
                tables.add("fact_project_finance")
    elif intent == "contract":
        tables.add("dim_contract")
        if is_detail:
            tables.update({"dim_project", "dim_customer"})
        if is_detail or metric in {"contract_progress", "billing_gap", "billed_value"}:
            tables.add("fact_contract_billing")

    if not tables:
        return []
    return sorted(tables)


def _required_columns_for_plan(plan: QueryPlan) -> list[str]:
    detail_mode = plan.detail_level == "detail" or plan.query_mode == "breakdown"
    has_metric_kpi = any(str(k).strip().lower() in effective_metric_names() for k in (plan.kpis or []))
    # default_detail_fields comes from the heavy_industry REGISTRY; for non-heavy
    # tenants fall through to the (template-aware) coverage_profile instead so the
    # validator can't demand heavy columns and trigger heavy-SQL regeneration.
    if (
        detail_mode
        and plan.intent in STRICT_SCHEMA_INTENTS
        and not has_metric_kpi
        and get_current_org_template() == "heavy_industry"
    ):
        entity_spec = REGISTRY.entity_by_type.get(plan.intent)
        if entity_spec and entity_spec.default_detail_fields:
            return [str(col).strip() for col in entity_spec.default_detail_fields if str(col).strip()]

    coverage = [str(col).strip() for col in plan.coverage_profile if str(col).strip()]
    if coverage:
        if plan.time_grain != "none":
            temporal_fields = {"period", "date", "billing_date", "period_month"}
            if not any(field.lower() in temporal_fields for field in coverage):
                coverage.append("period")
        return coverage

    dimension = plan.dimensions[0] if plan.dimensions else ""
    metric = plan.ranking_metric or (plan.kpis[0] if plan.kpis else "revenue")
    fields = [dimension, metric]
    if plan.time_grain != "none":
        fields.append("period")
    return [f for f in fields if f]


def _validate_sql_result_against_plan(
    sql: str,
    columns: list[str],
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None = None,
) -> list[str]:
    violations: list[str] = []
    normalized_columns = {col.strip().lower() for col in columns if isinstance(col, str)}
    order_clause = _extract_order_by_clause(sql)
    detail_mode = plan.detail_level == "detail" or plan.query_mode == "breakdown"
    has_metric_kpi = any(str(k).strip().lower() in effective_metric_names() for k in (plan.kpis or []))
    strict_detail_mode = detail_mode and plan.intent in STRICT_SCHEMA_INTENTS and not has_metric_kpi
    resolved = (conversation_context or {}).get("resolved_reference") or {}
    is_relationship_lookup = isinstance(resolved, dict) and str(resolved.get("operation", "")).strip().lower() == "relationship_lookup"

    if not is_relationship_lookup:
        required_tables = set(_required_tables_for_plan(plan))
        if required_tables:
            used_tables = set(extract_tables(sql))
            missing_tables = sorted(required_tables - used_tables)
            if missing_tables:
                violations.append(f"Thiếu bảng bắt buộc: {', '.join(missing_tables)}")

    if plan.query_mode in {"ranking", "breakdown"}:
        expected_limit = max(1, int(plan.limit or 1))
        actual_limit = _extract_limit_value(sql)
        if actual_limit is None or actual_limit != expected_limit:
            violations.append(f"LIMIT phải bằng {expected_limit}")

    if detail_mode:
        required_columns = [col.lower() for col in _required_columns_for_plan(plan)]
        missing_columns = [col for col in required_columns if col not in normalized_columns]
        if missing_columns:
            violations.append(f"Thiếu cột bắt buộc: {', '.join(missing_columns)}")

    if is_relationship_lookup:
        source_type = str(resolved.get("source_entity_type", "")).strip().lower()
        target_type = str(resolved.get("target_entity_type", "")).strip().lower()
        expected_columns = [
            ENTITY_TYPE_TO_DIMENSION.get(source_type, ""),
            ENTITY_TYPE_TO_DIMENSION.get(target_type, ""),
        ]
        expected_columns = [col for col in expected_columns if col]
        missing = [col for col in expected_columns if col not in normalized_columns]
        if missing:
            violations.append(f"Thiếu cột quan hệ nguồn/đích: {', '.join(missing)}")

    metric = (plan.ranking_metric or (plan.kpis[0] if plan.kpis else "")).strip().lower()
    if not is_relationship_lookup and metric and plan.intent != "generic" and not strict_detail_mode:
        if not _payload_has_metric(metric, normalized_columns):
            violations.append(f"Thiếu metric trong payload cho '{metric}'")

    # F4 (dev brief 2026-07-11): "downtime_hours_by_reason" is, by name, a
    # by-reason breakdown — a result missing the reason_code column is a single
    # scalar total (QA saw one row "74,27" instead of a per-reason breakdown),
    # never a valid answer for this metric. Excludes query_mode=="trend": the
    # dashboard's own 6-month downtime trend card legitimately groups this same
    # metric by month, not by reason (planner_sql_nonheavy._mechanical_trend_6m).
    if metric == "downtime_hours_by_reason" and plan.query_mode != "trend" and "reason_code" not in normalized_columns:
        violations.append("Thiếu cột reason_code cho chỉ số downtime_hours_by_reason (phải group theo nguyên nhân)")

    if plan.query_mode in {"ranking", "trend", "comparison", "risk"} and not order_clause:
        violations.append("Thiếu ORDER BY cho truy vấn xếp hạng/so sánh/xu hướng/rủi ro")

    # F2 (dev brief 2026-07-11): a metric whose builder legitimately orders by an
    # ALIAS column (e.g. ar_days_outstanding's "who owes most" framing orders by
    # outstanding_amount, not the literal metric name) must not be flagged as a
    # violation — that spurious violation was triggering an LLM "correction" that
    # discarded the correct amount-ordered deterministic SQL and regenerated SQL
    # ordered by days instead. Accept any of the metric's known alias columns.
    if plan.query_mode in {"ranking", "risk"} and metric and order_clause and plan.intent != "generic":
        metric_order_tokens = {metric} | _metric_alias_candidates(metric)
        if not any(token in order_clause for token in metric_order_tokens):
            violations.append(f"ORDER BY phải ưu tiên metric '{metric}'")

    if plan.time_grain != "none":
        has_time_bucket_column = bool(
            {"period", "month", "date", "billing_date", "period_month"} & normalized_columns
        )
        if not has_time_bucket_column:
            violations.append("Thiếu cột thời gian (period/date) theo time_grain")
        if plan.query_mode in {"trend", "comparison"} and order_clause and ("period" not in order_clause and "month" not in order_clause):
            violations.append("ORDER BY phải chứa period cho truy vấn trend/comparison")

    return violations


# F3 (dev brief 2026-07-11): metrics that are ALWAYS expressed 0–100 points and
# for which a realistic business value is essentially never under 1 point — a
# sub-1 value is the signature of a stacked unit/computation bug (QA saw
# otd_pct=0.50 when truth was 44.4), not a legitimate tiny percentage. Scoped
# narrowly: unlike defect_rate_pct or similar, on-time-delivery is never
# realistically <1% for any functioning business, so this heuristic has no
# false-positive risk for that specific metric.
_STRICT_0_100_PERCENTAGE_METRICS = {"otd_pct"}


def _validate_percentage_metric_range(metric: str, rows: list[dict[str, Any]], columns: list[str]) -> None:
    """Fail loud (raise) instead of rendering an implausible sub-1 percentage.

    Raises ValueError with an honest, non-technical message — never renders the
    wrong number. Never raises for metrics outside the strict set above.
    """
    if metric not in _STRICT_0_100_PERCENTAGE_METRICS or not rows:
        return
    value_column = next((col for col in columns if isinstance(col, str) and col.strip().lower() == metric), None)
    if not value_column:
        return
    for row in rows:
        value = row.get(value_column)
        if value is None:
            continue
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            continue
        if 0 < numeric < 1:
            raise ValueError(
                f"Giá trị '{metric}' tính được ({numeric}) bất thường thấp cho một chỉ số phần trăm — "
                "nghi ngờ lỗi tính toán đơn vị. Vui lòng thử lại hoặc liên hệ hỗ trợ thay vì tin vào số này."
            )


async def _execute_sql_query(db_path: str, sql: str) -> tuple[list[dict], list[str]]:
    query_text = str(sql or "").strip().lower()
    is_read_query = bool(re.match(r"^(select|with)\b", query_text, flags=re.IGNORECASE))
    if is_read_query:
        # Observability net for the "heavy-first" bug class: loud-warn (log + Sentry)
        # when a non-heavy tenant's SQL touches a heavy-only table. Detection only —
        # never raises. See docs/audit/heavy-first-default-class-2026-06-14.md.
        _warn_if_heavy_leak(sql)

    # Trial orgs always read the shared SQLite demo dataset, even when the
    # platform connector is Postgres — they have no per-tenant data. db_path is
    # already the demo file (see _resolve_query_db_path), so we just force the
    # SQLite connector for this request instead of the global Postgres one.
    from request_context import get_current_user_role
    force_sqlite = get_current_user_role().strip().lower() == "trial"
    connector_type = "sqlite" if force_sqlite else None
    effective_connector = connector_type or str(settings.DATA_CONNECTOR or "").strip().lower()

    connect_target = db_path
    connect_uri = db_path.startswith("file:")
    if is_read_query and effective_connector == "sqlite":
        if connect_uri:
            if "mode=" not in connect_target.lower() and not connect_target.lower().startswith("file::memory:"):
                delimiter = "&" if "?" in connect_target else "?"
                connect_target = f"{connect_target}{delimiter}mode=ro"
        elif os.path.exists(db_path):
            resolved = Path(db_path).resolve().as_posix()
            connect_target = f"file:{resolved}?mode=ro"
            connect_uri = True

    timeout_seconds = max(float(settings.SQL_TIMEOUT_SECONDS or 0), 0.0)

    try:
        connector = build_data_connector(connect_target, connector_type=connector_type)
        return await connector.execute(sql)
    except (sqlite3.OperationalError, RuntimeError) as exc:
        raw_message = str(exc).strip()
        lowered = raw_message.lower()
        window_alias_error = _window_alias_filter_error(sql, raw_message)
        if window_alias_error:
            raise ValueError(window_alias_error) from exc
        if "interrupted" in lowered:
            raise TimeoutError(
                f"SQL execution exceeded timeout ({timeout_seconds:.1f}s)"
            ) from exc
        if "relation" in lowered and "does not exist" in lowered:
            raise ValueError(_relation_missing_message(raw_message)) from exc
        if "no such table" in lowered:
            raise ValueError(_relation_missing_message(raw_message)) from exc
        if "no such column" in lowered:
            raise ValueError(f"SQL không tương thích schema hiện tại: {raw_message}") from exc
        # Any other OperationalError (ambiguous column, syntax errors, window function misuse variants, etc.)
        # must be wrapped as ValueError so the correction loop in run_pipeline can handle it.
        raise ValueError(f"SQL không hợp lệ hoặc lỗi SQLite runtime: {raw_message}") from exc


def _extract_missing_table(raw_message: str) -> str | None:
    """Extract tenant table name from Postgres 'relation "x" does not exist' or SQLite 'no such table: x'."""
    import re as _re
    m = _re.search(r'relation\s+"([^"]+)"', raw_message, _re.IGNORECASE)
    if m:
        return m.group(1).strip().lower()
    m = _re.search(r'no such table:\s*(\S+)', raw_message, _re.IGNORECASE)
    if m:
        return m.group(1).strip().lower()
    return None


def _table_label_vi(industry: str, table_name: str) -> str:
    """Return a human-readable Vietnamese label for the table, falling back to the raw name."""
    if not industry or not table_name:
        return table_name
    try:
        from import_specs import load_import_meta
        meta = load_import_meta(industry)
        col_meta = meta.get("columns") or {}
        # Use the label_vi of the first column for this table as a proxy
        for col_key, col_val in col_meta.items():
            tbl, _, _col = col_key.partition(".")
            if tbl == table_name and isinstance(col_val, dict) and col_val.get("label_vi"):
                # Just return the table name nicely formatted; the column label is too specific
                break
    except Exception:
        pass
    # Humanise: drop dim_/fact_ prefix, replace underscores
    stem = table_name
    for prefix in ("dim_", "fact_"):
        if stem.startswith(prefix):
            stem = stem[len(prefix):]
            break
    cleaned = stem.replace("_", " ").strip()
    return cleaned or table_name


def _relation_missing_message(raw_message: str = "") -> str:
    fallback = (
        "Bảng dữ liệu này chưa có trong workspace của bạn. "
        "Vui lòng kiểm tra lại file Excel đã upload hoặc thử câu hỏi khác phù hợp với dữ liệu hiện có."
    )

    from request_context import get_current_org_id, get_current_user_role

    if get_current_user_role().strip().lower() == "trial":
        return fallback

    org_id = str(get_current_org_id("") or "").strip()
    if not org_id:
        return fallback

    try:
        from org_store import get_org
        from readiness import build_org_readiness

        org = get_org(org_id)
        if org and not bool(build_org_readiness(org).get("has_data")):
            return (
                "Workspace này chưa có dữ liệu riêng. "
                "Vui lòng vào Setup để chọn template và upload file Excel trước khi hỏi."
            )

        # D.1 nhánh 1: paid + has_data=True + relation missing → identify sheet
        if org and raw_message:
            missing_table = _extract_missing_table(raw_message)
            if missing_table:
                industry = str((org or {}).get("industry") or "").strip()
                label = _table_label_vi(industry, missing_table)
                return (
                    f"Câu hỏi này cần dữ liệu từ sheet '{label}', "
                    "nhưng workspace của bạn chưa có bảng này. "
                    "Vui lòng bổ sung trong Setup."
                )
    except Exception:
        return fallback
    return fallback


async def _enrich_rows_with_memory_ids(
    db_path: str,
    rows: list[dict[str, Any]],
    columns: list[str],
) -> list[dict[str, Any]]:
    if not rows:
        return rows

    normalized_columns = {str(col).strip().lower() for col in columns}
    candidates = [cfg for cfg in MEMORY_ID_LOOKUP_CONFIG if cfg[0] in normalized_columns and cfg[1] not in normalized_columns]
    if not candidates:
        return rows
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        return rows

    enriched_rows = [dict(row) for row in rows]
    async with aiosqlite.connect(db_path, uri=db_path.startswith("file:")) as db:
        db.row_factory = aiosqlite.Row
        for name_field, id_field, table_name in candidates:
            query = f"SELECT {name_field} AS n, {id_field} AS i FROM {table_name}"
            async with db.execute(query) as cursor:
                fetched = await cursor.fetchall()
            lookup: dict[str, Any] = {}
            for item in fetched:
                raw_name = item["n"]
                if raw_name is None:
                    continue
                key = str(raw_name).strip().lower()
                if key and key not in lookup:
                    lookup[key] = item["i"]

            for row in enriched_rows:
                row_key = next((k for k in row.keys() if str(k).strip().lower() == name_field), None)
                if not row_key:
                    continue
                raw_value = row.get(row_key)
                if raw_value is None:
                    continue
                mapped = lookup.get(str(raw_value).strip().lower())
                if mapped is not None:
                    row[id_field] = mapped

    return enriched_rows


def _filter_entities_for_output(
    entities: list[EntityResolution],
    question: str,
    sql: str,
    rows: list[dict],
) -> list[EntityResolution]:
    question_lower = question.lower()
    sql_lower = sql.lower()

    row_values: list[str] = []
    for row in rows[:30]:
        for value in row.values():
            if isinstance(value, str):
                row_values.append(value.lower())
    row_text = " ".join(row_values)

    filtered: list[EntityResolution] = []
    seen: set[str] = set()

    for entity in entities:
        canonical = entity.canonical.lower().strip()
        raw_input = entity.raw_input.lower().strip()

        if not canonical or canonical in seen:
            continue

        is_confident = entity.resolution_method == "alias" or entity.confidence >= 0.86
        related_by_data = canonical in sql_lower or canonical in row_text
        related_by_alias_mention = (
            entity.resolution_method == "alias"
            and len(raw_input) >= 4
            and raw_input in question_lower
        )
        is_related = related_by_data or related_by_alias_mention

        if is_confident and is_related:
            filtered.append(entity)
            seen.add(canonical)

    filtered.sort(
        key=lambda e: (
            0 if e.resolution_method == "alias" else 1,
            -e.confidence,
            e.canonical,
        )
    )
    return filtered[:3]


# ─── M3: planner-level coverage guard ──────────────────────────────────────────

# Dimension keyword → (required_table, user-friendly label)
_DIMENSION_COVERAGE: dict[str, tuple[str, str]] = {
    "product_name": ("dim_product", "danh mục sản phẩm"),
    "product":      ("dim_product", "danh mục sản phẩm"),
    "sku":          ("dim_product", "danh mục sản phẩm"),
    "customer_name":("dim_customer", "danh mục khách hàng"),
    "customer":     ("dim_customer", "danh mục khách hàng"),
    "machine_name": ("dim_machine", "danh sách máy móc"),
    "machine":      ("dim_machine", "danh sách máy móc"),
    "machine_type": ("dim_machine", "danh sách máy móc"),
}

# KPIs that require non-zero cogs data to produce meaningful numbers
_COST_DEPENDENT_KPIS: frozenset[str] = frozenset({
    "gross_margin_pct", "gross_margin", "gross_profit", "margin",
    "bien_loi_nhuan", "loi_nhuan_gop",
})

_OTD_DEPENDENT_KPIS: frozenset[str] = frozenset({
    "otd_pct", "late_order_rate", "order_lead_time_days",
})

_DEFECT_REASON_DEPENDENT_KPIS: frozenset[str] = frozenset({
    "defect_by_reason",
})

_RELIABILITY_DEPENDENT_KPIS: frozenset[str] = frozenset({
    "mtbf_hours", "mttr_hours",
})


def _coverage_table_has_rows(table_name: str, db_path: str, org_id: str) -> bool:
    """Synchronous check: does the table have ≥1 row? Fail-open (True) on any error."""
    try:
        connector = str(getattr(settings, "DATA_CONNECTOR", "sqlite") or "sqlite").strip().lower()
        if connector == "postgres":
            from postgres_pool import acquire
            db_url = str(getattr(settings, "DATABASE_URL", "") or "").strip()
            if not org_id or not db_url:
                return True
            with acquire(db_url, org_id=org_id, include_public=False) as conn:
                with conn.transaction():
                    row = conn.execute(f"SELECT 1 FROM {table_name} LIMIT 1").fetchone()
            return row is not None
        else:
            import sqlite3 as _sqlite3
            with _sqlite3.connect(db_path) as _conn:
                row = _conn.execute(f"SELECT 1 FROM {table_name} LIMIT 1").fetchone()
            return row is not None
    except Exception:
        return True  # fail-open: can't verify → allow pipeline


def _coverage_cogs_has_data(db_path: str, org_id: str, template: str) -> bool:
    """Synchronous check: does the template's sales table have non-zero cogs? Fail-open (True)."""
    table_col: dict[str, tuple[str, str]] = {
        "commerce_logistics":      ("fact_sales", "cogs"),
        "mechanical_manufacturing":("fact_sales_order", "cogs"),
    }
    if template not in table_col:
        return True  # unknown template → fail-open
    table, col = table_col[template]
    try:
        connector = str(getattr(settings, "DATA_CONNECTOR", "sqlite") or "sqlite").strip().lower()
        if connector == "postgres":
            from postgres_pool import acquire
            db_url = str(getattr(settings, "DATABASE_URL", "") or "").strip()
            if not org_id or not db_url:
                return True
            with acquire(db_url, org_id=org_id, include_public=False) as conn:
                with conn.transaction():
                    row = conn.execute(
                        f"SELECT 1 FROM {table} WHERE {col} IS NOT NULL AND {col} > 0 LIMIT 1"
                    ).fetchone()
            return row is not None
        else:
            import sqlite3 as _sqlite3
            with _sqlite3.connect(db_path) as _conn:
                row = _conn.execute(
                    f"SELECT 1 FROM {table} WHERE {col} IS NOT NULL AND {col} > 0 LIMIT 1"
                ).fetchone()
            return row is not None
    except Exception:
        return True  # fail-open


def _coverage_where_has_rows(table_name: str, predicate_sql: str, db_path: str, org_id: str) -> bool:
    """Synchronous existence probe with a fixed predicate. Fail-open on errors."""
    try:
        connector = str(getattr(settings, "DATA_CONNECTOR", "sqlite") or "sqlite").strip().lower()
        sql = f"SELECT 1 FROM {table_name} WHERE {predicate_sql} LIMIT 1"
        if connector == "postgres":
            from postgres_pool import acquire

            db_url = str(getattr(settings, "DATABASE_URL", "") or "").strip()
            if not org_id or not db_url:
                return True
            with acquire(db_url, org_id=org_id, include_public=False) as conn:
                with conn.transaction():
                    row = conn.execute(sql).fetchone()
            return row is not None
        else:
            import sqlite3 as _sqlite3

            with _sqlite3.connect(db_path) as _conn:
                row = _conn.execute(sql).fetchone()
            return row is not None
    except Exception:
        return True


def _build_capability_gap_response(
    question: str,
    planner: Any,
    entities: Any,
    missing_labels: list[str],
    missing_tables: list[str],
    gap_kind: str = "coverage",
) -> dict[str, Any]:
    """Full run_pipeline-shaped result for an M3 coverage gap.

    Mirrors the clarification short-circuit return so every key the downstream
    response builders read (question, sql, columns, rows, entity_resolutions, …)
    is present — a partial dict here raises KeyError in the /api/query[/stream]
    handlers. The user-facing message is rendered from ``data_gap`` by
    ``_build_missing_data_insight`` (same path as other missing-data answers).
    """
    missing_str = " và ".join(missing_labels) if missing_labels else "dữ liệu liên quan"
    unlock_hint = f"Import {missing_str} để mở khóa câu hỏi này."
    try:
        planner_dump = planner.model_dump() if planner is not None else {}
    except Exception:
        planner_dump = {}
    requested_metric = ""
    try:
        requested_metric = str(
            getattr(planner, "ranking_metric", "")
            or ((getattr(planner, "kpis", []) or [""])[0])
            or ""
        ).strip().lower()
    except Exception:
        requested_metric = ""
    try:
        entity_dump = [e.model_dump() for e in (entities or [])]
    except Exception:
        entity_dump = []
    return _json_safe({
        "question": question,
        # "" (not None): QueryResponse.sql is a required str, validated at the API
        # boundary. A None here 400s the whole response — surfaced when T2 abstain
        # first routed a HEAVY-template query here (M3's gap is heavy-exempt, so the
        # None never reached the heavy serializer before). Empty = "no SQL was run".
        "sql": "",
        "columns": [],
        "column_labels": {},
        "rows": [],
        "query_mode": "capability_gap",
        "planner": planner_dump,
        "planner_profile": None,
        "plan_violations": [],
        "data_gap": {
            # For T2 honest-abstain (unsupported measure) suppress the incidental
            # latched metric so the user-facing copy leads with the missing topic
            # (e.g. "dữ liệu phát thải / ESG"), not "chỉ số 'doanh thu'".
            "requested_metric": "" if gap_kind == "unsupported_measure" else requested_metric,
            "missing_fields": missing_labels,
            "available_metrics": [],
            "suggested_questions": [unlock_hint],
            "gap_kind": gap_kind,
        },
        "correction_attempted": False,
        "correction_attempts": 0,
        "correction_reasons": ["capability_gap"],
        "sql_generation_attempts": 0,
        "entity_resolutions": entity_dump,
        "rbac_filters_applied": [],
        "decision": None,
        "few_shot_examples_used": [],
        "semantic_sql_cache_hit": None,
        "cached": False,
        "tables_used": [],
        "capability_gap": {
            "kind": "capability_gap",
            "message_vi": f"Câu này cần {missing_str} — workspace chưa có dữ liệu đó.",
            "missing_labels": missing_labels,
            "unlock_hint": unlock_hint,
        },
    })


def _check_coverage_gap(
    planner: Any,
    db_path: str,
    org_id: str,
    template: str,
    question: str = "",
    entities: Any = None,
) -> dict[str, Any] | None:
    """M3 (brief): planner coverage guard.

    Called immediately after build_query_plan — before SQL generation. If required
    dimension tables or cost columns are missing, return a capability_gap dict so the
    pipeline short-circuits without generating SQL.

    Fail-open: any exception returns None (pipeline continues).
    Heavy_industry uses its own established path — guard skipped there.
    """
    if template == "heavy_industry":
        return None
    try:
        dimensions = [str(d).lower().strip() for d in (planner.dimensions or [])]
        kpis      = [str(k).lower().strip() for k in (planner.kpis or [])]

        # Anchor check: guard only fires when at least one of the template's primary
        # fact tables has data. If the workspace is completely empty,
        # _maybe_empty_table_insight handles it post-SQL. This prevents false
        # capability_gap on fresh/test DBs. Mechanical sales/margin questions read
        # fact_sales_order (not fact_production_run), so both count as "non-empty".
        _TEMPLATE_PRIMARY_FACTS: dict[str, tuple[str, ...]] = {
            "commerce_logistics":       ("fact_sales",),
            "mechanical_manufacturing": ("fact_production_run", "fact_sales_order"),
            "real_estate_services":     ("fact_transaction",),
        }
        primary_facts = _TEMPLATE_PRIMARY_FACTS.get(template, ())
        if primary_facts and not any(
            _coverage_table_has_rows(t, db_path, org_id) for t in primary_facts
        ):
            return None  # empty workspace — defer to post-SQL empty-table insight

        missing_tables: list[str] = []
        missing_labels: list[str] = []
        seen_tables: set[str] = set()

        # Dimension-level check: does the required master table have rows?
        for dim in dimensions:
            if dim not in _DIMENSION_COVERAGE:
                continue
            table_name, label = _DIMENSION_COVERAGE[dim]
            if table_name in seen_tables:
                continue
            seen_tables.add(table_name)
            if not _coverage_table_has_rows(table_name, db_path, org_id):
                missing_tables.append(table_name)
                missing_labels.append(label)

        # Cost KPI check: does fact table have non-zero cogs?
        if any(k in _COST_DEPENDENT_KPIS for k in kpis):
            if not _coverage_cogs_has_data(db_path, org_id, template):
                missing_labels.append("dữ liệu giá vốn")

        if template == "mechanical_manufacturing":
            if any(k in _OTD_DEPENDENT_KPIS for k in kpis):
                has_otd_data = _coverage_where_has_rows(
                    "fact_sales_order",
                    "status = 'shipped' AND actual_ship_date IS NOT NULL AND promised_date IS NOT NULL",
                    db_path,
                    org_id,
                )
                if not has_otd_data:
                    missing_labels.append("ngày giao thực tế / dữ liệu giao hàng thực tế")

            if any(k in _DEFECT_REASON_DEPENDENT_KPIS for k in kpis):
                has_defect_reason = _coverage_where_has_rows(
                    "fact_production_run",
                    "defect_reason IS NOT NULL AND TRIM(defect_reason) <> ''",
                    db_path,
                    org_id,
                )
                if not has_defect_reason:
                    missing_labels.append("nhóm nguyên nhân lỗi")

            if any(k in _RELIABILITY_DEPENDENT_KPIS for k in kpis):
                has_unplanned_downtime = _coverage_where_has_rows(
                    "fact_downtime",
                    "reason_code IS NOT NULL AND reason_code <> 'planned_pm'",
                    db_path,
                    org_id,
                )
                if not has_unplanned_downtime:
                    missing_tables.append("fact_downtime")
                    missing_labels.append("dữ liệu sự cố dừng máy ngoài planned_pm")

        if not missing_labels:
            return None

        return _build_capability_gap_response(
            question,
            planner,
            entities,
            list(dict.fromkeys(missing_labels)),
            list(dict.fromkeys(missing_tables)),
        )

    except Exception:
        return None  # fail-open: coverage check error must never block the pipeline


def resolve_dataset_cache_state(access_context: dict[str, Any] | None) -> tuple[dict[str, str], bool]:
    org_id = str((access_context or {}).get("org_id") or "default").strip() or "default"
    try:
        from org_store import get_org

        org = get_org(org_id) or {}
        dataset_version = "|".join(
            part
            for part in (
                str(org.get("active_import_batch_id") or "").strip(),
                str(org.get("active_imported_at") or "").strip(),
                str(org.get("active_sqlite_db_path") or "").strip(),
            )
            if part
        )
        cache_safe = True
    except Exception:
        dataset_version = ""
        cache_safe = False
    return {"org_id": org_id, "dataset_version": dataset_version}, cache_safe


def _dataset_cache_meta(access_context: dict[str, Any] | None) -> dict[str, str]:
    return resolve_dataset_cache_state(access_context)[0]


# ── #7: current-period empty → latest-period fallback ───────────────────────
# "tháng này / quý này / năm nay / tuần này / hôm nay" scope a query to the
# current calendar period. On freshly-imported historical data that period is
# usually empty → an honest-but-useless "no data" panel. When such a query
# returns 0 rows we re-run it once with the current-period phrase stripped (→
# the latest available data) and attach a notice so the number is never silently
# presented as if it were the current period.
_CURRENT_PERIOD_NOTICE = "Kỳ hiện tại chưa có dữ liệu — đang hiển thị số liệu gần nhất có sẵn."
_CURRENT_PERIOD_RE = re.compile(
    r"(?:\b(?:trong|vào|vao|của|cua|theo)\s+)?"
    r"\b(?:"
    r"(?:tháng|thang|quý|quy|tuần|tuan)\s+(?:này|nay)"
    r"|(?:năm|nam)\s+(?:nay|này)"
    r"|(?:hôm|hom)\s+nay"
    r")\b",
    flags=re.IGNORECASE,
)


def _is_current_period_question(question: str) -> bool:
    return bool(_CURRENT_PERIOD_RE.search(str(question or "")))


def _strip_current_period_phrase(question: str) -> str:
    stripped = _CURRENT_PERIOD_RE.sub(" ", str(question or ""))
    stripped = re.sub(r"\s+([,.;])", r"\1", stripped)
    return re.sub(r"\s{2,}", " ", stripped).strip()


def _should_force_audited_deterministic(planner: Any) -> bool:
    """True when the plan's primary KPI is a mechanical metric whose deterministic
    builder is audited to match the dashboard. run_pipeline forces
    strategy='deterministic' for these so the LLM planner (or a refinement→llm flip)
    can't re-plan them into a divergent number (QA re-test 2026-07-12: OTD 0.50 vs
    44.4; "OEE tháng 5" empty). build_deterministic_sql returns None → LLM fallback
    for any plan it can't build, so forcing the strategy never yields an empty result.
    Scoped to the audited KPI set + mechanical template (the current pilot)."""
    if get_current_org_template() != "mechanical_manufacturing":
        return False
    kpis = list(getattr(planner, "kpis", None) or [])
    primary = (kpis[0] if kpis else (getattr(planner, "ranking_metric", "") or "")).strip().lower()
    return primary in MECHANICAL_AUDITED_DETERMINISTIC_KPIS


def _should_preserve_deterministic_followup(
    planner: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> bool:
    """Keep a PMO entity-swap follow-up on its audited deterministic path.

    PMO swaps carry ``enforce_scope=False`` because the new department replaces,
    rather than ANDs with, the previous department. The generic follow-up guard
    otherwise forces every such plan to the LLM path, which drops the carried
    ``pmo_overdue``/status tags and can return a confident unfiltered count.
    """
    if not isinstance(conversation_context, dict) or conversation_context.get("enforce_scope") is not False:
        return False
    if str(getattr(planner, "strategy", "") or "").strip().lower() != "deterministic":
        return False
    rationale = str(getattr(planner, "rationale", "") or "").lower()
    return "pmo_shape=" in rationale and "pmo-context-followup" in rationale


def _is_empty_result(rows: list[dict[str, Any]]) -> bool:
    """True for a genuinely empty result — no rows, OR the single no-GROUP-BY
    aggregate row a dimensionless "SELECT SUM(...)" query always emits even when
    zero source rows matched (SUM/ROUND → NULL, COUNT → 0). `not rows` alone
    cannot see this (len == 1), which let a "tháng này" total silently run over
    all-time data with no filter match instead of triggering the #7 fallback
    below (F1, dev brief 2026-07-11)."""
    if not rows:
        return True
    return len(rows) == 1 and all(v is None or v == 0 for v in rows[0].values())


async def run_pipeline(
    question: str,
    db_path: str = "./ptsc_demo.db",
    conversation_context: dict[str, Any] | None = None,
    access_context: dict[str, Any] | None = None,
    _period_fallback: bool = False,
):
    primary_intent = _detect_primary_dimension_intent(question)
    heuristic = heuristic_plan(question, primary_intent=primary_intent)
    heuristic_profile = _planner_profile_name(heuristic)
    uses_external_sql_generator = getattr(generate_sql, "__module__", "") != "llm"
    dataset_cache_meta, dataset_cache_safe = resolve_dataset_cache_state(access_context)
    cache_meta = {
        "primary_intent": primary_intent or "",
        "heuristic_profile": heuristic_profile,
        "planner_rationale": heuristic.rationale or "",
        "followup": bool(conversation_context),
        **dataset_cache_meta,
    }

    # Step 1: Cache
    use_cache = (
        conversation_context is None
        and not bool((access_context or {}).get("rbac_enabled"))
        and not uses_external_sql_generator
        and dataset_cache_safe
    )
    if use_cache:
        cached = get_query_cache(question, cache_meta=cache_meta)
        if cached:
            cached = _json_safe(cached)
            cached["cached"] = True
            if settings.ENABLE_DECISION_LAYER and not cached.get("decision"):
                cached["decision"] = _decision_metadata(heuristic, question)
            return cached

    # Step 2: Resolve entities with full-question alias then 3/2/1-gram phrases.
    normalized_question = normalize_text(question)
    entities: list[EntityResolution] = []
    seen_canonical: set[str] = set()

    def add_entity(resolved: EntityResolution | None) -> None:
        if resolved and resolved.canonical not in seen_canonical:
            entities.append(resolved)
            seen_canonical.add(resolved.canonical)

    if normalized_question in ENTITY_ALIASES:
        add_entity(
            EntityResolution(
                raw_input=question,
                canonical=ENTITY_ALIASES[normalized_question],
                entity_type="project",
                confidence=1.0,
                resolution_method="alias",
            )
        )

    tokens = normalized_question.split()
    for phrase in build_ngrams(tokens, max_n=3):
        add_entity(await mdm_resolver.resolve_entity(phrase))

    # Step 3: LLM SQL
    _catalog = metric_prompt_catalog()
    _hint_lines = [
        f"- {name}: source_table={info.get('source_table') or 'n/a'}"
        + (f", label={info['label']}" if info.get("label") else "")
        for name, info in sorted(_catalog.items())
        if info.get("source_table")
    ]
    _entity_hints = "\n".join(_hint_lines) if _hint_lines else "(no template-specific hints available)"
    prompt = SQL_SYSTEM_PROMPT.format(
        schema=load_current_schema_ddl(),
        kpis=json.dumps(_catalog, ensure_ascii=False),
        entity_hints=_entity_hints,
        max_rows=settings.MAX_RESULT_ROWS
    )
    prompt_entities = _prepare_entities_for_prompt(entities, question)
    planner = await build_query_plan(question, primary_intent, conversation_context)

    # T2 honest-abstain: the question asks for an out-of-schema measure
    # (emissions/payroll/CSAT/safety — no template backs it). Short-circuit to a
    # low-confidence capability-gap response BEFORE any SQL, for ALL templates
    # (unlike the M3 guard below which is heavy-exempt). This is the fix for the
    # "confidently answers an unanswerable question" failure: the planner used to
    # latch onto an incidental dimension keyword and return a wrong-but-confident
    # listing. Applies to every strategy (the measure is unanswerable regardless).
    if getattr(planner, "abstain", False):
        from planner_intent import unsupported_measure_label
        _measure_label = unsupported_measure_label(getattr(planner, "abstain_reason", "") or "")
        return _build_capability_gap_response(
            question=question,
            planner=planner,
            entities=entities,
            missing_labels=[_measure_label] if _measure_label else [],
            missing_tables=[],
            gap_kind="unsupported_measure",
        )

    # M3: coverage guard — short-circuit before SQL if required dimension/cost data is absent.
    # Wired here (after planner, before SQL gen) so BOTH /api/query and /api/query/stream
    # go through the same chokepoint. Fail-open: error in guard → pipeline continues.
    _coverage_org_id = str((access_context or {}).get("org_id") or "default")
    _coverage_template = get_current_org_template()
    if _coverage_template != "heavy_industry":
        _gap = await asyncio.to_thread(
            _check_coverage_gap, planner, db_path, _coverage_org_id, _coverage_template,
            question, entities,
        )
        if _gap is not None:
            return _gap

    has_previous_planner = bool(isinstance(conversation_context, dict) and conversation_context.get("previous_planner"))
    temporal_refinement_followup = has_previous_planner and _is_temporal_refinement_followup(question)
    planner_rationale = str(getattr(planner, "rationale", "") or "").lower()
    preserve_deterministic_refinement = (
        planner.strategy == "deterministic"
        and ("implicit-metric-followup" in planner_rationale or "refinement-followup" in planner_rationale)
    ) or _should_preserve_deterministic_followup(planner, conversation_context)

    if (temporal_refinement_followup or (isinstance(conversation_context, dict) and conversation_context.get("enforce_scope") is False)) and not preserve_deterministic_refinement:
        planner = planner.model_copy(deep=True)
        planner.strategy = "llm"

    refinement_force_llm = (temporal_refinement_followup or (
        isinstance(conversation_context, dict) and conversation_context.get("enforce_scope") is False
    )) and not preserve_deterministic_refinement

    if planner.intent in STRICT_SCHEMA_INTENTS and planner.complexity != "hard" and not refinement_force_llm:
        planner.strategy = "deterministic"
        if planner.detail_level == "detail":
            planner.query_mode = "breakdown"

    resolved_reference = (conversation_context or {}).get("resolved_reference") or {}
    if isinstance(resolved_reference, dict) and resolved_reference:
        planner.strategy = "deterministic"

    # F5 (dev brief 2026-07-11): fire the plan-time heavy-leak signal BEFORE any SQL
    # is generated — a profile-resolution failure (e.g. a heavy-only metric resolving
    # for a non-heavy tenant) can raise out of validate_sql_or_raise below, so this
    # must run first or the signal never fires.
    _warn_if_heavy_leak_at_plan_time(_required_tables_for_plan(planner))

    planner_profile = _planner_profile_name(planner)
    plan_violation_history: list[str] = []
    correction_reasons: list[str] = []
    rbac_filters_applied: list[dict[str, Any]] = []
    correction_attempts = 0
    sql_generation_attempts = 0
    # T2: self-verify state (initialised here so they're always defined in result assembly)
    self_verify_passed: bool | None = None
    self_verify_abstain: bool = False
    # Keep compatibility with monkeypatched tests that expect sql_engine.generate_sql to be used.
    if uses_external_sql_generator:
        planner = planner.model_copy(deep=True)
        planner.strategy = "llm"
        planner_profile = _planner_profile_name(planner)
    # C5 (QA re-test 2026-07-12): the LAST decision point before SQL generation.
    # OTD/OEE-class mechanical KPIs have audited deterministic builders that mirror
    # the dashboard; the LLM planner (heuristic_confidence ≤ 0.9) and the
    # temporal-refinement→llm flip above can otherwise re-plan them into a divergent
    # answer (QA saw OTD rendered 0.50 vs 44.4; "OEE tháng 5" empty). Force the
    # deterministic builder here so BOTH divergence paths are covered. Scoped to the
    # audited KPI set + mechanical template; build_deterministic_sql returns None →
    # LLM fallback for anything it can't build, so this never forces an empty result.
    elif _should_force_audited_deterministic(planner):
        planner = planner.model_copy(deep=True)
        planner.strategy = "deterministic"
        planner_profile = _planner_profile_name(planner)

    sql: str | None = None
    # SQL emitted by a deterministic builder (or QUERY_COMPILER), captured so a later
    # execution failure can be attributed to the builder and fired loud (the #4 class).
    # Stays None on the LLM path. See _warn_if_deterministic_builder_failed.
    deterministic_builder_sql: str | None = None
    if planner.strategy == "deterministic":
        sql = build_deterministic_sql(planner, conversation_context)
        # QUERY_COMPILER (metadata_registry) only knows the static heavy_industry
        # metrics (revenue/cost/profit -> fact_project_finance), so its output is
        # invalid for other templates. Skip it for non-heavy so the plan falls
        # through to the template-aware LLM SQL path instead of emitting a query
        # against a non-existent fact_project_finance table.
        if not sql and get_current_org_template() == "heavy_industry":
            metric = (planner.ranking_metric or (planner.kpis[0] if planner.kpis else "")).strip().lower()
            dimension = planner.dimensions[0] if planner.dimensions else ""
            compiled_sql, _debug = QUERY_COMPILER.compile_metric_query(
                metric=metric,
                dimension_field=dimension,
                limit=planner.limit,
                conversation_context=conversation_context,
            )
            if compiled_sql:
                sql = compiled_sql
        if sql:
            sql = _apply_compiler_temporal_filter(question, planner, sql)
            sql = validate_sql_or_raise(sql)
            deterministic_builder_sql = sql

    # Query Decomposition: detect multi-hop questions and route to composition engine.
    # Runs AFTER deterministic SQL attempt (if deterministic succeeded, skip decomposition).
    # Runs BEFORE LLM SQL generation (decomposition replaces the LLM single-shot path).
    if not sql and settings.ENABLE_QUERY_DECOMPOSITION and not conversation_context:
        try:
            from decomposer import decompose
            from metric_registry import get_current_org_template as _get_template
            _decomp_plan = await decompose(question, _get_template(), conversation_context)
            if _decomp_plan.is_multi_hop and not _decomp_plan.fallback_to_single_hop:
                from composition_engine import execute_decomposed_query
                composed_result = await execute_decomposed_query(
                    plan=_decomp_plan,
                    question=question,
                    db_path=db_path,
                    access_context=access_context,
                    conversation_context=conversation_context,
                )
                if use_cache and composed_result:
                    set_query_cache(question, composed_result, cache_meta=cache_meta)
                return composed_result
        except Exception as decomp_err:
            logger.warning("Decomposition failed, continuing with single-hop: %s", decomp_err)

    required_columns = _required_columns_for_plan(planner)
    required_tables = _required_tables_for_plan(planner)
    few_shot_examples = _retrieve_few_shot_examples(db_path, question, required_tables)
    decision = _decision_metadata(planner, question) if settings.ENABLE_DECISION_LAYER else None
    semantic_sql_cache_hit: dict[str, Any] | None = None

    # Confidence-based abort: if the planner is very uncertain AND there's no
    # deterministic SQL AND no semantic cache hit, return a clarification response
    # instead of generating likely-wrong SQL. This avoids wasting LLM tokens on
    # questions the system can't confidently answer.
    if (
        decision
        and decision.get("mode") == "clarification"
        and not sql
        and not conversation_context  # don't abort follow-ups
    ):
        # Check semantic cache first — might have a prior good answer
        semantic_sql_cache_hit = _lookup_semantic_sql(db_path, question, required_tables)
        if not semantic_sql_cache_hit:
            # Abort: return clarification response without generating SQL
            return _json_safe({
                "question": question,
                "sql": None,
                "columns": [],
                "column_labels": {},
                "rows": [],
                "query_mode": "clarification",
                "planner": planner.model_dump(),
                "planner_profile": planner_profile,
                "plan_violations": [],
                "data_gap": None,
                "correction_attempted": False,
                "correction_attempts": 0,
                "correction_reasons": ["confidence_abort"],
                "sql_generation_attempts": 0,
                "entity_resolutions": [e.model_dump() for e in entities],
                "rbac_filters_applied": [],
                "decision": decision,
                "few_shot_examples_used": few_shot_examples,
                "semantic_sql_cache_hit": None,
                "cached": False,
                "tables_used": [],
                "clarification_message": decision.get("explanation", "Câu hỏi chưa đủ rõ để phân tích."),
            })
        else:
            sql = validate_sql_or_raise(str(semantic_sql_cache_hit.get("sql") or ""))

    if not sql and conversation_context is None and not bool((access_context or {}).get("rbac_enabled")):
        if semantic_sql_cache_hit is None:
            semantic_sql_cache_hit = _lookup_semantic_sql(db_path, question, required_tables)
        if semantic_sql_cache_hit and not sql:
            sql = validate_sql_or_raise(str(semantic_sql_cache_hit.get("sql") or ""))

    user_payload = {
        "question": question,
        "primary_intent": primary_intent,
        "planner": planner.model_dump(),
        "planner_complexity": planner.complexity,
        # SQL pipeline must default to saving model (gpt-5.4-nano) for stable routing.
        "force_mode": "saving",
        "required_limit": planner.limit,
        "required_columns": required_columns,
        "required_tables": required_tables,
        "few_shot_examples": few_shot_examples,
        "conversation_context": conversation_context,
        "previous_sql": (conversation_context or {}).get("previous_sql", "") if isinstance(conversation_context, dict) else "",
        "previous_columns": (conversation_context or {}).get("previous_columns", []) if isinstance(conversation_context, dict) else [],
        "resolved_entities": [
            {
                "raw_input": e.raw_input,
                "canonical": e.canonical,
                "entity_type": e.entity_type,
                "confidence": e.confidence,
            }
            for e in prompt_entities
        ],
    }

    async def _generate_sql_from_payload(payload: dict[str, Any]) -> str:
        nonlocal sql_generation_attempts
        sql_generation_attempts += 1
        return validate_sql_or_raise(await generate_sql(prompt, json.dumps(payload, ensure_ascii=False)))

    if not sql:
        sql = await _generate_sql_from_payload(user_payload)

    planner_intent = str((planner.intent or "")).strip().lower()
    # INTENT_GUARDRAIL_INTENTS enforces heavy_industry-specific table schema (dim_asset,
    # dim_vendor, etc.). Skip for non-heavy templates where these intents are meaningless
    # and the LLM planner may have incorrectly assigned a heavy intent (e.g. "asset") to
    # a commerce/real_estate/mechanical question.
    _is_heavy_intent_guardrail_applicable = get_current_org_template() == "heavy_industry"
    if (not uses_external_sql_generator) and _is_heavy_intent_guardrail_applicable and planner_intent in INTENT_GUARDRAIL_INTENTS and not _sql_matches_intent(sql, planner_intent):
        correction_attempts += 1
        correction_reasons.append("planner_intent_mismatch")
        correction_payload = {
            **user_payload,
            "previous_sql": sql,
            "force_mode": "saving",
            "violation": (
                f"SQL trước đó không bám đúng schema intent '{planner_intent}'. "
                "Hãy tạo lại SQL chỉ theo đúng entity chính của planner."
            ),
        }
        sql = await _generate_sql_from_payload(correction_payload)
        if not _sql_matches_intent(sql, planner_intent):
            raise ValueError(
                f"Không thể tạo SQL đúng intent schema mới '{planner_intent}'."
            )

    if (not uses_external_sql_generator) and primary_intent and not _sql_matches_intent(sql, primary_intent):
        correction_attempts += 1
        correction_reasons.append("intent_mismatch")
        correction_payload = {
            **user_payload,
            "previous_sql": sql,
            "force_mode": "saving",
            "violation": (
                f"SQL trước đó không bám đúng dimension chính cho intent '{primary_intent}'. "
                "Hãy sửa SQL để bám đúng intent câu hỏi."
            ),
        }
        sql = await _generate_sql_from_payload(correction_payload)

        if not _sql_matches_intent(sql, primary_intent):
            raise ValueError("Không thể tạo SQL đúng intent câu hỏi (khách hàng/dự án/hợp đồng).")

    if (not uses_external_sql_generator) and conversation_context and not _sql_matches_followup_context(sql, conversation_context):
        correction_attempts += 1
        correction_reasons.append("followup_context_mismatch")
        correction_payload = {
            **user_payload,
            "previous_sql": sql,
            "force_mode": "saving",
            "violation": (
                "SQL follow-up chưa bám phạm vi conversation_context. "
                "Hãy lọc kết quả đúng theo focus_values trong conversation_context."
            ),
        }
        sql = await _generate_sql_from_payload(correction_payload)

        if not _sql_matches_followup_context(sql, conversation_context):
            raise ValueError("Không thể tạo SQL bám đúng ngữ cảnh hội thoại của câu hỏi trước.")

    sql, rbac_filters_applied = _apply_row_level_filters(sql, access_context)
    sql = validate_sql_or_raise(sql)

    # Step 4: Execute + validate against planner coverage profile.
    try:
        rows, columns = await _execute_sql_query(db_path, sql)
    except ValueError as exec_error:
        if not _is_schema_mismatch_error(exec_error):
            raise

        correction_attempts += 1
        correction_reasons.append("schema_mismatch")
        # Fail-loud (Sentry) if the SQL that failed came straight from a deterministic
        # builder and was NOT already LLM-regenerated by an intent/followup correction —
        # a builder emitting dialect-invalid SQL is the #4 class and should never be
        # silent. Behaviour is unchanged; the LLM fallback below still runs.
        if deterministic_builder_sql is not None and not any(
            r in correction_reasons
            for r in ("planner_intent_mismatch", "intent_mismatch", "followup_context_mismatch")
        ):
            _warn_if_deterministic_builder_failed(deterministic_builder_sql, exec_error)
        runtime_violation_hint = (
            ""
            if "window function" not in str(exec_error).lower()
            else "Lưu ý: Với window function, không được lọc alias trong WHERE cùng cấp; dùng CTE/subquery trước rồi mới WHERE ở lớp ngoài. "
        )
        correction_payload = {
            **user_payload,
            "previous_sql": sql,
            "force_mode": "saving",
            "violation": (
                f"{exec_error}. {runtime_violation_hint}"
                "Hãy tạo lại SQL tương thích SQLite runtime, chỉ dùng bảng/cột hiện có theo SCHEMA_DDL, "
                "và giữ đúng intent/planner."
            ),
        }
        sql = await _generate_sql_from_payload(correction_payload)
        sql, rbac_filters_applied = _apply_row_level_filters(sql, access_context)
        sql = validate_sql_or_raise(sql)

        if primary_intent and not _sql_matches_intent(sql, primary_intent):
            raise ValueError("Không thể tạo SQL đúng intent sau khi sửa lỗi schema runtime.")
        if conversation_context and not _sql_matches_followup_context(sql, conversation_context):
            raise ValueError("Không thể giữ đúng phạm vi follow-up sau khi sửa lỗi schema runtime.")

        rows, columns = await _execute_sql_query(db_path, sql)
    except TimeoutError as timeout_error:
        correction_attempts += 1
        correction_reasons.append("sql_timeout")
        correction_payload = {
            **user_payload,
            "previous_sql": sql,
            "force_mode": "saving",
            "violation": (
                f"{timeout_error}. SQL quá nặng hoặc thiếu điều kiện lọc. "
                "Hãy tạo lại SQL nhẹ hơn theo đúng planner, ưu tiên index-friendly filters, nhóm/limit hợp lý."
            ),
        }
        sql = await _generate_sql_from_payload(correction_payload)
        sql, rbac_filters_applied = _apply_row_level_filters(sql, access_context)
        sql = validate_sql_or_raise(sql)

        if primary_intent and not _sql_matches_intent(sql, primary_intent):
            raise ValueError("Không thể tạo SQL đúng intent sau khi sửa lỗi timeout runtime.")
        if conversation_context and not _sql_matches_followup_context(sql, conversation_context):
            raise ValueError("Không thể giữ đúng phạm vi follow-up sau khi sửa lỗi timeout runtime.")

        rows, columns = await _execute_sql_query(db_path, sql)

    rows = await _enrich_rows_with_memory_ids(db_path, rows, columns)
    rows = _json_safe(rows)
    rows = _clamp_oee_rows(rows, columns, planner)

    # ── T2: Self-verify loop (SELF_VERIFY_ENABLED flag, fail-open) ───────────
    # Run post-execute sanity checks on the LLM path only. If an anomaly is
    # detected, re-ask the LLM once with the anomaly hint injected. If the retry
    # still fails verify, abstain with low confidence rather than returning a
    # confidently wrong answer. Capped at 1 retry, never blocks on error.
    self_verify_passed: bool | None = None
    self_verify_abstain: bool = False
    if (
        settings.SELF_VERIFY_ENABLED
        and not uses_external_sql_generator
        and str(getattr(planner, "strategy", "") or "").strip().lower() == "llm"
    ):
        try:
            from self_verify import run_self_verify
            sv_result = run_self_verify(rows, columns, planner, question)
            if not sv_result.passed:
                self_verify_passed = False
                # One retry with anomaly hint
                try:
                    retry_payload = {
                        **user_payload,
                        "previous_sql": sql,
                        "force_mode": "saving",
                        "violation": (
                            f"Kết quả SQL có dấu hiệu bất thường: {sv_result.anomaly_hint} "
                            "Hãy xem xét lại SQL và sửa nếu cần; nếu câu hỏi thực sự không có dữ liệu "
                            "hãy trả về SELECT NULL AS result WHERE 1=0 để hệ thống nhận diện đúng."
                        ),
                    }
                    retry_sql = await _generate_sql_from_payload(retry_payload)
                    retry_sql, _ = _apply_row_level_filters(retry_sql, access_context)
                    retry_sql = validate_sql_or_raise(retry_sql, strategy="llm")
                    retry_rows, retry_columns = await _execute_sql_query(db_path, retry_sql)
                    retry_rows = await _enrich_rows_with_memory_ids(db_path, retry_rows, retry_columns)
                    retry_rows = _json_safe(retry_rows)
                    sv_retry = run_self_verify(retry_rows, retry_columns, planner, question)
                    if sv_retry.passed:
                        # Retry fixed the anomaly — use the new result
                        sql = retry_sql
                        rows = retry_rows
                        columns = retry_columns
                        self_verify_passed = True
                        correction_reasons.append("self_verify_retry_fixed")
                    else:
                        # Retry still anomalous → abstain
                        self_verify_abstain = True
                        correction_reasons.append("self_verify_abstain")
                        logger.warning(
                            "self_verify: retry did not resolve anomaly — abstaining. "
                            "intent=%s question=%.120s",
                            getattr(planner, "intent", ""), question,
                        )
                except Exception as retry_err:
                    # Retry failed with an exception — fail-open, keep original answer
                    logger.debug("self_verify retry error (fail-open): %s", retry_err)
                    self_verify_passed = False  # verify failed, but we keep original
            else:
                self_verify_passed = True
        except Exception as sv_err:
            logger.debug("self_verify outer error (fail-open): %s", sv_err)
            self_verify_passed = None  # unknown — neutral

    data_gap: dict[str, Any] | None = None
    plan_violations = [] if uses_external_sql_generator else _validate_sql_result_against_plan(sql, columns, planner, conversation_context)
    if plan_violations:
        plan_violation_history.extend(plan_violations)
        correction_attempts += 1
        correction_reasons.append("planner_profile_violation")
        correction_payload = {
            **user_payload,
            "previous_sql": sql,
            "force_mode": "saving",
            "violation": (
                "SQL chưa đáp ứng planner profile. "
                f"Yêu cầu cần đạt: {'; '.join(plan_violations)}"
            ),
        }
        sql = await _generate_sql_from_payload(correction_payload)
        sql, rbac_filters_applied = _apply_row_level_filters(sql, access_context)
        sql = validate_sql_or_raise(sql)

        if primary_intent and not _sql_matches_intent(sql, primary_intent):
            raise ValueError(
                f"Planner profile '{planner_profile}' chưa đáp ứng sau correction: sai intent câu hỏi"
            )
        if conversation_context and not _sql_matches_followup_context(sql, conversation_context):
            raise ValueError(
                f"Planner profile '{planner_profile}' chưa đáp ứng sau correction: sai phạm vi follow-up context"
            )

        rows, columns = await _execute_sql_query(db_path, sql)
        rows = await _enrich_rows_with_memory_ids(db_path, rows, columns)
        residual_violations = _validate_sql_result_against_plan(sql, columns, planner, conversation_context)
        if residual_violations:
            plan_violation_history.extend(residual_violations)
            data_gap = _build_missing_data_profile(planner, columns, residual_violations)
            if not data_gap:
                raise ValueError(
                    f"Planner profile '{planner_profile}' chưa đáp ứng: {'; '.join(residual_violations)}"
                )
            correction_reasons.append("missing_data_controlled_fallback")

    _validate_percentage_metric_range(
        (planner.ranking_metric or (planner.kpis[0] if planner.kpis else "")).strip().lower(),
        rows,
        columns,
    )

    display_entities = _filter_entities_for_output(entities, question, sql, rows)

    # Determine if we should abstain (self-verify decided the answer is untrustworthy).
    _is_abstain_response = self_verify_abstain
    _abstain_message = (
        "Hệ thống không đủ dữ liệu để trả lời câu hỏi này một cách chắc chắn. "
        "Vui lòng thử lại với câu hỏi cụ thể hơn hoặc kiểm tra dữ liệu đã import."
    ) if _is_abstain_response else None

    # T2: AST enforce was active when SQL_AST_MODE=enforce and strategy=llm.
    _ast_enforce_active = (
        str(settings.SQL_AST_MODE or "").strip().lower() == "enforce"
        and str(getattr(planner, "strategy", "") or "").strip().lower() == "llm"
    )

    result = _json_safe({
        "question": question,
        "sql": sql,
        "columns": columns,
        "column_labels": field_labels(columns),
        "rows": rows,
        "query_mode": "abstain" if _is_abstain_response else planner.query_mode,
        "planner": planner.model_dump(),
        "planner_profile": planner_profile,
        "plan_violations": list(dict.fromkeys(plan_violation_history)),
        "data_gap": data_gap,
        "correction_attempted": correction_attempts > 0,
        "correction_attempts": correction_attempts,
        "correction_reasons": correction_reasons,
        "sql_generation_attempts": sql_generation_attempts,
        "entity_resolutions": [e.model_dump() for e in display_entities],
        "rbac_filters_applied": rbac_filters_applied,
        "decision": decision,
        "few_shot_examples_used": few_shot_examples,
        "semantic_sql_cache_hit": semantic_sql_cache_hit,
        "cached": False,
        "tables_used": extract_tables(sql),
        # T2 trust metadata
        "self_verify_passed": self_verify_passed,
        "abstained": _is_abstain_response,
        "abstain_message": _abstain_message,
        "ast_enforced": _ast_enforce_active,
        "data_period_notice": None,
    })

    # #7: a current-period question ("... tháng này") that returned nothing on
    # historical data → retry once with the period phrase stripped so the user
    # sees the latest available data instead of an empty panel, with a notice.
    if not _period_fallback and _is_empty_result(rows) and _is_current_period_question(question):
        stripped_q = _strip_current_period_phrase(question)
        if stripped_q and stripped_q != question.strip():
            try:
                fallback = await run_pipeline(
                    stripped_q, db_path, conversation_context, access_context,
                    _period_fallback=True,
                )
            except Exception as fb_err:
                logger.debug("current-period fallback failed (fail-open): %s", fb_err)
                fallback = None
            if isinstance(fallback, dict) and fallback.get("rows"):
                fallback = dict(fallback)
                fallback["data_period_notice"] = _CURRENT_PERIOD_NOTICE
                fallback["cached"] = False
                return fallback

    if (
        settings.ENABLE_SEMANTIC_SQL_CACHE
        and semantic_sql_cache_hit is None
        and conversation_context is None
        and not bool((access_context or {}).get("rbac_enabled"))
    ):
        _store_semantic_sql(db_path, question, sql, result["tables_used"])

    if use_cache:
        set_query_cache(question, result, cache_meta=cache_meta)
    return result
