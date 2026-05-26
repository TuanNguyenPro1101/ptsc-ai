from __future__ import annotations

from dataclasses import dataclass, field
import heapq
import re
from typing import Any

from semantic import JOIN_PATHS, METRIC_SOURCES, TABLE_METADATA


@dataclass(frozen=True)
class EntitySpec:
    entity_type: str
    table: str
    id_field: str
    label_field: str
    aliases_vi: list[str]
    aliases_en: list[str]
    default_detail_fields: list[str]
    memory_fields: list[str]
    dimension_fields: list[str]
    searchable_fields: list[str]
    canonical_sort_field: str

    @property
    def all_aliases(self) -> list[str]:
        return list(dict.fromkeys([*self.aliases_vi, *self.aliases_en]))


@dataclass(frozen=True)
class RelationshipEdge:
    from_table: str
    to_table: str
    from_field: str
    to_field: str
    relationship_type: str
    semantic_name: str
    cost: float = 1.0


@dataclass(frozen=True)
class MetricSpec:
    metric: str
    source_table: str
    expression: str
    default_aggregation: str
    date_field: str | None
    grain: list[str]
    supported_dimensions: list[str]


@dataclass
class PathResolution:
    tables: list[str]
    edges: list[RelationshipEdge]
    total_cost: float
    fanout_risk: bool = False


@dataclass
class CompiledScope:
    sql: str
    scope_role: str
    filter_field: str
    value_count: int


class RelationshipGraph:
    def __init__(self, edges: list[RelationshipEdge], table_metadata: dict[str, dict[str, Any]]):
        self.edges = edges
        self.table_metadata = table_metadata
        self.adjacency: dict[str, list[tuple[str, RelationshipEdge]]] = {}
        for edge in edges:
            self.adjacency.setdefault(edge.from_table, []).append((edge.to_table, edge))
            self.adjacency.setdefault(edge.to_table, []).append(
                (
                    edge.from_table,
                    RelationshipEdge(
                        from_table=edge.to_table,
                        to_table=edge.from_table,
                        from_field=edge.to_field,
                        to_field=edge.from_field,
                        relationship_type=edge.relationship_type,
                        semantic_name=f"{edge.semantic_name}_rev",
                        cost=edge.cost,
                    ),
                )
            )

    def _table_penalty(self, table: str, prefer_dimension_edges: bool) -> float:
        if not prefer_dimension_edges:
            return 0.0
        table_type = str((self.table_metadata.get(table) or {}).get("table_type", "")).strip().lower()
        if table_type == "fact":
            return 0.35
        return 0.0

    def find_path(
        self,
        source_table: str,
        target_table: str,
        *,
        prefer_dimension_edges: bool = True,
        preferred_tables: set[str] | None = None,
        avoid_many_facts: bool = True,
    ) -> PathResolution | None:
        if source_table == target_table:
            return PathResolution(tables=[source_table], edges=[], total_cost=0.0, fanout_risk=False)

        preferred_tables = preferred_tables or set()
        queue: list[tuple[float, str, list[str], list[RelationshipEdge]]] = []
        heapq.heappush(queue, (0.0, source_table, [source_table], []))
        best_cost_by_state: dict[tuple[str, int], float] = {}

        while queue:
            cost, table, tables, edges = heapq.heappop(queue)
            fact_count = sum(1 for t in tables if t.startswith("fact_"))
            state_key = (table, fact_count)
            if cost > best_cost_by_state.get(state_key, float("inf")):
                continue

            if table == target_table:
                fanout_risk = fact_count > 1
                return PathResolution(tables=tables, edges=edges, total_cost=cost, fanout_risk=fanout_risk)

            for next_table, edge in self.adjacency.get(table, []):
                if next_table in tables:
                    continue

                next_fact_count = fact_count + (1 if next_table.startswith("fact_") else 0)
                if avoid_many_facts and next_fact_count > 2:
                    continue

                edge_cost = float(edge.cost)
                edge_cost += self._table_penalty(next_table, prefer_dimension_edges)
                if next_table in preferred_tables or table in preferred_tables:
                    edge_cost -= 0.25

                next_cost = cost + max(0.05, edge_cost)
                next_state_key = (next_table, next_fact_count)
                if next_cost >= best_cost_by_state.get(next_state_key, float("inf")):
                    continue

                best_cost_by_state[next_state_key] = next_cost
                heapq.heappush(
                    queue,
                    (
                        next_cost,
                        next_table,
                        [*tables, next_table],
                        [*edges, edge],
                    ),
                )

        return None


class MetadataRegistry:
    def __init__(self) -> None:
        self.entities: list[EntitySpec] = self._build_entities()
        self.entity_by_type: dict[str, EntitySpec] = {spec.entity_type: spec for spec in self.entities}
        self.entity_by_table: dict[str, EntitySpec] = {spec.table: spec for spec in self.entities}

        self.dimension_to_entity_type: dict[str, str] = {}
        for spec in self.entities:
            self.dimension_to_entity_type[spec.id_field] = spec.entity_type
            self.dimension_to_entity_type[spec.label_field] = spec.entity_type
            for field_name in spec.dimension_fields:
                self.dimension_to_entity_type[str(field_name).strip().lower()] = spec.entity_type

        self.entity_type_to_dimension: dict[str, str] = {
            spec.entity_type: spec.label_field for spec in self.entities
        }
        self.entity_type_to_id_field: dict[str, str] = {
            spec.entity_type: spec.id_field for spec in self.entities
        }

        self.source_patterns = self._build_source_patterns()
        self.strong_source_patterns = self._build_strong_source_patterns()
        self.target_patterns = self._build_target_patterns()

        self.relationship_edges = self._build_relationship_edges()
        self.relationship_graph = RelationshipGraph(self.relationship_edges, TABLE_METADATA)

        self.metric_specs = self._build_metric_specs()
        self.metric_by_name: dict[str, MetricSpec] = {spec.metric: spec for spec in self.metric_specs}

        self.validate()

    def _build_entities(self) -> list[EntitySpec]:
        return [
            EntitySpec(
                entity_type="business_unit",
                table="dim_business_unit",
                id_field="business_unit_id",
                label_field="unit_name",
                aliases_vi=["đơn vị", "đơn vị kinh doanh", "khối", "business unit"],
                aliases_en=["business unit", "unit", "bu"],
                default_detail_fields=["business_unit_id", "unit_code", "unit_name", "operation_zone", "manager_name", "established_date"],
                memory_fields=["business_unit_id", "unit_name"],
                dimension_fields=["business_unit_id", "unit_name", "unit_code"],
                searchable_fields=["unit_name", "unit_code", "manager_name"],
                canonical_sort_field="unit_name",
            ),
            EntitySpec(
                entity_type="customer",
                table="dim_customer",
                id_field="customer_id",
                label_field="customer_name",
                aliases_vi=["khách hàng", "đối tác"],
                aliases_en=["customer", "client"],
                default_detail_fields=["customer_id", "customer_name", "customer_type", "industry_segment", "country", "risk_tier"],
                memory_fields=["customer_id", "customer_name"],
                dimension_fields=["customer_id", "customer_name"],
                searchable_fields=["customer_name", "industry_segment", "country"],
                canonical_sort_field="customer_name",
            ),
            EntitySpec(
                entity_type="service_type",
                table="dim_service_type",
                id_field="service_type_id",
                label_field="service_name",
                aliases_vi=["dịch vụ", "loại dịch vụ"],
                aliases_en=["service", "service type"],
                default_detail_fields=["service_type_id", "service_code", "service_name", "category"],
                memory_fields=["service_type_id", "service_name"],
                dimension_fields=["service_type_id", "service_name"],
                searchable_fields=["service_name", "service_code", "category"],
                canonical_sort_field="service_name",
            ),
            EntitySpec(
                entity_type="employee",
                table="dim_employee",
                id_field="employee_id",
                label_field="full_name",
                aliases_vi=["nhân sự", "nhân viên", "người phụ trách"],
                aliases_en=["employee", "staff", "owner"],
                default_detail_fields=["employee_id", "full_name", "title", "department", "hire_date", "skill_band"],
                memory_fields=["employee_id", "full_name"],
                dimension_fields=["employee_id", "full_name"],
                searchable_fields=["full_name", "title", "department"],
                canonical_sort_field="full_name",
            ),
            EntitySpec(
                entity_type="vendor",
                table="dim_vendor",
                id_field="vendor_id",
                label_field="vendor_name",
                aliases_vi=["nhà cung cấp", "nhà thầu", "vendor"],
                aliases_en=["vendor", "supplier", "contractor"],
                default_detail_fields=["vendor_id", "vendor_name", "vendor_type", "country", "rating"],
                memory_fields=["vendor_id", "vendor_name"],
                dimension_fields=["vendor_id", "vendor_name"],
                searchable_fields=["vendor_name", "vendor_type", "country"],
                canonical_sort_field="vendor_name",
            ),
            EntitySpec(
                entity_type="asset",
                table="dim_asset",
                id_field="asset_id",
                label_field="asset_name",
                aliases_vi=["tài sản", "thiết bị"],
                aliases_en=["asset", "equipment"],
                default_detail_fields=["asset_id", "asset_name", "asset_type", "business_unit_id", "commissioning_date", "status", "owner_department"],
                memory_fields=["asset_id", "asset_name"],
                dimension_fields=["asset_id", "asset_name"],
                searchable_fields=["asset_name", "asset_type", "owner_department"],
                canonical_sort_field="asset_name",
            ),
            EntitySpec(
                entity_type="project",
                table="dim_project",
                id_field="project_id",
                label_field="project_name",
                aliases_vi=["dự án", "công trình"],
                aliases_en=["project"],
                default_detail_fields=["project_id", "project_name", "business_unit_id", "project_manager_id", "project_type", "start_date", "end_date", "planned_progress"],
                memory_fields=["project_id", "project_name"],
                dimension_fields=["project_id", "project_name", "business_unit_id"],
                searchable_fields=["project_name", "business_unit", "project_type"],
                canonical_sort_field="project_name",
            ),
            EntitySpec(
                entity_type="contract",
                table="dim_contract",
                id_field="contract_id",
                label_field="contract_name",
                aliases_vi=["hợp đồng", "hđ"],
                aliases_en=["contract"],
                default_detail_fields=["contract_id", "contract_name", "project_id", "customer_id", "service_type_id", "contract_type", "contract_value", "signed_date", "status"],
                memory_fields=["contract_id", "contract_name"],
                dimension_fields=["contract_id", "contract_name", "contract_type"],
                searchable_fields=["contract_name", "contract_type", "status"],
                canonical_sort_field="contract_name",
            ),
            EntitySpec(
                entity_type="work_package",
                table="dim_work_package",
                id_field="work_package_id",
                label_field="work_package_name",
                aliases_vi=["gói công việc", "hạng mục", "wbs"],
                aliases_en=["work package", "wbs"],
                default_detail_fields=["work_package_id", "work_package_name", "contract_id", "project_id", "wp_owner_id", "planned_start_date", "planned_end_date", "weight"],
                memory_fields=["work_package_id", "work_package_name"],
                dimension_fields=["work_package_id", "work_package_name"],
                searchable_fields=["work_package_name"],
                canonical_sort_field="work_package_name",
            ),
        ]

    def _build_source_patterns(self) -> dict[str, re.Pattern[str]]:
        suffix = r"(này|đó|trên|kể\s*trên|vừa\s*(nêu|nhắc|nói|phân\s*tích|phan\s*tich)|vừa\s*rồi|above|these|those|this\s*group)"
        out: dict[str, re.Pattern[str]] = {}
        for spec in self.entities:
            aliases = [re.escape(alias) for alias in spec.all_aliases if alias.strip()]
            if not aliases:
                continue
            alias_expr = "|".join(sorted(aliases, key=len, reverse=True))
            out[spec.entity_type] = re.compile(
                rf"((các|những|nhóm|list|danh\s*sách).*(?:{alias_expr}).*{suffix})|((?:{alias_expr}).*{suffix})",
                flags=re.IGNORECASE,
            )
        return out

    def _build_strong_source_patterns(self) -> dict[str, re.Pattern[str]]:
        """Patterns that *require* an explicit determiner ('các/những/nhóm/...')
        before the alias. Used as a higher-precedence pass in
        `detect_source_entity_type` so that a question like
        'nhân sự nào phụ trách các gói công việc này' resolves to
        `work_package` instead of `employee`.
        """
        suffix = r"(này|đó|trên|kể\s*trên|vừa\s*(nêu|nhắc|nói|phân\s*tích|phan\s*tich)|vừa\s*rồi|above|these|those|this\s*group)"
        out: dict[str, re.Pattern[str]] = {}
        for spec in self.entities:
            aliases = [re.escape(alias) for alias in spec.all_aliases if alias.strip()]
            if not aliases:
                continue
            alias_expr = "|".join(sorted(aliases, key=len, reverse=True))
            out[spec.entity_type] = re.compile(
                rf"(các|những|nhóm|list|danh\s*sách).*(?:{alias_expr}).*{suffix}",
                flags=re.IGNORECASE,
            )
        return out

    def _build_target_patterns(self) -> dict[str, re.Pattern[str]]:
        out: dict[str, re.Pattern[str]] = {}
        for spec in self.entities:
            aliases = [re.escape(alias) for alias in spec.all_aliases if alias.strip()]
            if not aliases:
                continue
            alias_expr = "|".join(sorted(aliases, key=len, reverse=True))
            out[spec.entity_type] = re.compile(rf"(?:{alias_expr})", flags=re.IGNORECASE)
        return out

    def _build_relationship_edges(self) -> list[RelationshipEdge]:
        # Structured edges used by graph compiler and shortest-path resolver.
        edges = [
            RelationshipEdge("dim_project", "dim_business_unit", "business_unit_id", "business_unit_id", "many_to_one", "project_business_unit", cost=1.2),
            # Do not rely on dim_project.project_manager_id directly because legacy DBs can miss this column.
            # Project <-> Employee relationships are resolved through fact_manpower edges below.
            RelationshipEdge("dim_asset", "dim_business_unit", "business_unit_id", "business_unit_id", "many_to_one", "asset_business_unit", cost=1.6),
            RelationshipEdge("dim_contract", "dim_project", "project_id", "project_id", "many_to_one", "contract_project", cost=0.8),
            RelationshipEdge("dim_contract", "dim_customer", "customer_id", "customer_id", "many_to_one", "contract_customer", cost=0.8),
            RelationshipEdge("dim_contract", "dim_service_type", "service_type_id", "service_type_id", "many_to_one", "contract_service_type", cost=0.8),
            RelationshipEdge("dim_work_package", "dim_contract", "contract_id", "contract_id", "many_to_one", "wp_contract", cost=0.8),
            RelationshipEdge("dim_work_package", "dim_project", "project_id", "project_id", "many_to_one", "wp_project", cost=0.85),
            RelationshipEdge("dim_work_package", "dim_employee", "wp_owner_id", "employee_id", "many_to_one", "wp_owner", cost=0.9),
            RelationshipEdge("fact_project_finance", "dim_project", "project_id", "project_id", "many_to_one", "finance_project", cost=1.0),
            RelationshipEdge("fact_contract_billing", "dim_contract", "contract_id", "contract_id", "many_to_one", "billing_contract", cost=1.0),
            RelationshipEdge("fact_work_progress", "dim_work_package", "work_package_id", "work_package_id", "many_to_one", "progress_wp", cost=1.0),
            RelationshipEdge("fact_purchase_order", "dim_contract", "contract_id", "contract_id", "many_to_one", "po_contract", cost=1.0),
            RelationshipEdge("fact_purchase_order", "dim_vendor", "vendor_id", "vendor_id", "many_to_one", "po_vendor", cost=1.0),
            RelationshipEdge("fact_manpower", "dim_project", "project_id", "project_id", "many_to_one", "manpower_project", cost=1.0),
            RelationshipEdge("fact_manpower", "dim_employee", "employee_id", "employee_id", "many_to_one", "manpower_employee", cost=1.0),
            RelationshipEdge("fact_asset_utilization", "dim_asset", "asset_id", "asset_id", "many_to_one", "asset_util_asset", cost=1.0),
            RelationshipEdge("fact_asset_utilization", "dim_project", "project_id", "project_id", "many_to_one", "asset_util_project", cost=1.0),
        ]

        # Keep JOIN_PATHS compatibility by validating referenced tables exist in metadata.
        valid_tables = set(TABLE_METADATA)
        filtered: list[RelationshipEdge] = []
        for edge in edges:
            if edge.from_table in valid_tables and edge.to_table in valid_tables:
                filtered.append(edge)
        return filtered

    def _build_metric_specs(self) -> list[MetricSpec]:
        return [
            MetricSpec("revenue", "fact_project_finance", "SUM({src}.revenue)", "sum", "date", ["project_id", "date"], ["project", "business_unit", "customer", "contract"]),
            MetricSpec("cost", "fact_project_finance", "SUM({src}.cost)", "sum", "date", ["project_id", "date"], ["project", "business_unit", "customer", "contract"]),
            MetricSpec("profit", "fact_project_finance", "SUM({src}.revenue) - SUM({src}.cost)", "sum", "date", ["project_id", "date"], ["project", "business_unit", "customer", "contract"]),
            MetricSpec("billed_value", "fact_contract_billing", "SUM({src}.billed_value)", "sum", "billing_date", ["contract_id", "billing_date"], ["contract", "project", "customer", "service_type"]),
            MetricSpec("billing_gap", "fact_contract_billing", "MAX({contract}.contract_value) - SUM({src}.billed_value)", "sum", "billing_date", ["contract_id", "billing_date"], ["contract", "project", "customer", "service_type"]),
            MetricSpec("contract_progress", "fact_contract_billing", "ROUND(SUM({src}.billed_value) / NULLIF(MAX({contract}.contract_value), 0), 4)", "ratio", "billing_date", ["contract_id", "billing_date"], ["contract", "project", "customer", "service_type"]),
            MetricSpec("earned_value", "fact_work_progress", "SUM({src}.earned_value)", "sum", "period_month", ["work_package_id", "period_month"], ["work_package", "contract", "project", "employee"]),
            MetricSpec("spi", "fact_work_progress", "ROUND(SUM({src}.earned_value) / NULLIF(SUM({src}.planned_value_to_date), 0), 4)", "ratio", "period_month", ["work_package_id", "period_month"], ["work_package", "contract", "project", "employee"]),
            MetricSpec("work_progress", "fact_work_progress", "AVG({src}.percent_complete)", "avg", "period_month", ["work_package_id", "period_month"], ["work_package", "contract", "project", "employee"]),
            MetricSpec("procurement_value", "fact_purchase_order", "SUM({src}.po_value)", "sum", "po_date", ["contract_id", "vendor_id", "po_date"], ["vendor", "contract", "project", "customer"]),
            MetricSpec("total_man_days", "fact_manpower", "SUM({src}.man_days)", "sum", "period_month", ["project_id", "employee_id", "period_month"], ["project", "employee", "contract", "customer"]),
            MetricSpec("asset_utilization_rate", "fact_asset_utilization", "ROUND(SUM({src}.utilization_hours) / NULLIF(SUM({src}.utilization_hours + {src}.downtime_hours), 0), 4)", "ratio", "period_month", ["asset_id", "project_id", "period_month"], ["asset", "project", "business_unit", "customer"]),
            MetricSpec("asset_downtime_hours", "fact_asset_utilization", "SUM({src}.downtime_hours)", "sum", "period_month", ["asset_id", "project_id", "period_month"], ["asset", "project", "business_unit", "customer"]),
            MetricSpec("operating_cost", "fact_asset_utilization", "SUM({src}.operating_cost)", "sum", "period_month", ["asset_id", "project_id", "period_month"], ["asset", "project", "business_unit", "customer"]),
            MetricSpec("contract_risk_score", "dim_contract", "AVG({src}.contract_risk_score)", "avg", "signed_date", ["contract_id", "signed_date"], ["contract", "project", "customer", "service_type"]),
            MetricSpec("project_risk_score", "dim_project", "AVG({src}.project_risk_score)", "avg", "start_date", ["project_id", "start_date"], ["project", "business_unit"]),
            MetricSpec("customer_revenue_risk_score", "dim_customer", "AVG({src}.customer_revenue_risk_score)", "avg", None, ["customer_id"], ["customer"]),
            MetricSpec("currency_usd_exposure", "dim_contract", "SUM({src}.currency_usd_exposure)", "sum", "signed_date", ["contract_id", "signed_date"], ["contract", "project", "customer", "service_type"]),
            MetricSpec("fx_impact_5pct", "dim_contract", "SUM({src}.currency_usd_exposure) * 0.05", "sum", "signed_date", ["contract_id", "signed_date"], ["contract", "project", "customer", "service_type"]),
        ]

    def detect_source_entity_type(self, question: str) -> str | None:
        text = (question or "").strip()
        # Pass 1: explicit-determiner phrasing ("các/những/nhóm + alias + này/đó/...")
        # is a stronger signal than a bare alias-with-suffix match because it
        # explicitly references the prior result group. Resolves ambiguity in
        # questions where multiple entity aliases co-occur, e.g.
        # "nhân sự nào phụ trách các gói công việc này".
        for entity_type, pattern in self.strong_source_patterns.items():
            if pattern.search(text):
                return entity_type
        # Pass 2: weaker pattern (alias + suffix without explicit determiner).
        for entity_type, pattern in self.source_patterns.items():
            if pattern.search(text):
                return entity_type
        if re.search(r"(các\s*cái\s*này|nhóm\s*này|danh\s*sách\s*này|những\s*điều\s*này)", text, flags=re.IGNORECASE):
            return "generic"
        return None

    def detect_target_entity_type(self, question: str) -> str | None:
        text = (question or "").strip()
        best_match: tuple[int, str] | None = None
        for entity_type, pattern in self.target_patterns.items():
            for match in pattern.finditer(text):
                if best_match is None or match.start() > best_match[0]:
                    best_match = (match.start(), entity_type)
        return best_match[1] if best_match else None

    def validate(self) -> None:
        for spec in self.entities:
            table_meta = TABLE_METADATA.get(spec.table)
            if not table_meta:
                raise ValueError(f"Missing TABLE_METADATA for entity table '{spec.table}'")
            primary_key = str(table_meta.get("primary_key", "")).strip()
            if primary_key and primary_key != spec.id_field:
                raise ValueError(f"Entity '{spec.entity_type}' id_field mismatch TABLE_METADATA primary_key")
            if not spec.label_field:
                raise ValueError(f"Entity '{spec.entity_type}' missing label_field")

        for metric, raw in METRIC_SOURCES.items():
            source_table = str((raw or {}).get("source_table", "")).strip()
            if source_table and source_table not in TABLE_METADATA:
                raise ValueError(f"METRIC_SOURCES references unknown table '{source_table}' for metric '{metric}'")


class ScopeCompiler:
    @staticmethod
    def _normalize_values(values: list[Any], max_values: int = 200) -> list[str]:
        import re as _re
        out: list[str] = []
        seen: set[str] = set()
        # Hard blocks: never part of legitimate entity names
        _HARD_BLOCKS = (";", "--", "/*", "*/")
        # Contextual blocks: SQL keywords in injection context
        _INJECTION_RX = (
            r"'\s*(or|and)\s+",
            r"'\s*(union|select|insert|update|delete|drop|alter)\s",
            r"\b(union\s+select|insert\s+into|delete\s+from|drop\s+table|alter\s+table)\b",
            r"\b(exec\s*\(|execute\s+)",
        )
        for value in values[:max_values]:
            cleaned = str(value).strip()
            if not cleaned:
                continue
            if len(cleaned) > 200:
                continue
            lowered = cleaned.lower()
            if any(p in lowered for p in _HARD_BLOCKS):
                continue
            if any(_re.search(rx, lowered) for rx in _INJECTION_RX):
                continue
            if lowered in seen:
                continue
            seen.add(lowered)
            out.append(cleaned)
        return out

    @staticmethod
    def _scope_filters_from_context(conversation_context: dict[str, Any] | None) -> list[tuple[str, list[str], str]]:
        if not conversation_context:
            return []

        resolved = conversation_context.get("resolved_reference") or {}
        out: list[tuple[str, list[str], str]] = []

        def pull(scope_payload: dict[str, Any], role: str) -> None:
            key_field = str(scope_payload.get("key_field", "")).strip().lower()
            values = scope_payload.get("scope_ids") or scope_payload.get("scope_values") or []
            if not key_field or not isinstance(values, list) or not values:
                return
            normalized = ScopeCompiler._normalize_values(values)
            if normalized:
                out.append((key_field, normalized, role))

        if isinstance(resolved, dict) and resolved:
            source_scope = resolved.get("source_scope") or {}
            anchor_scope = resolved.get("anchor_scope") or {}
            operation = str(resolved.get("operation", "")).strip().lower()

            pull(source_scope if isinstance(source_scope, dict) else {}, "source_scope")
            if operation == "relationship_lookup":
                pull(anchor_scope if isinstance(anchor_scope, dict) else {}, "anchor_scope")

            if not out:
                source_key_field = str(resolved.get("source_key_field", "")).strip().lower()
                source_values = resolved.get("source_values") or []
                if source_key_field and isinstance(source_values, list) and source_values:
                    normalized = ScopeCompiler._normalize_values(source_values)
                    if normalized:
                        out.append((source_key_field, normalized, "resolved_reference"))

        if not out:
            focus_dimension = str(conversation_context.get("focus_dimension", "")).strip().lower()
            focus_values = conversation_context.get("focus_values") or []
            if focus_dimension and isinstance(focus_values, list) and focus_values:
                normalized = ScopeCompiler._normalize_values(focus_values)
                if normalized:
                    out.append((focus_dimension, normalized, "focus"))
        return out

    @staticmethod
    def compile(
        conversation_context: dict[str, Any] | None,
        field_expr_map: dict[str, str],
    ) -> tuple[list[CompiledScope], list[dict[str, Any]]]:
        filters = ScopeCompiler._scope_filters_from_context(conversation_context)
        clauses: list[CompiledScope] = []
        debug: list[dict[str, Any]] = []

        for filter_field, values, scope_role in filters:
            mapped = field_expr_map.get(filter_field)
            applied = bool(mapped)
            debug.append(
                {
                    "scope_role": scope_role,
                    "filter_field": filter_field,
                    "value_count": len(values),
                    "applied": applied,
                    "reason": "field_not_mapped" if not applied else "ok",
                }
            )
            if not mapped:
                continue
            quoted = ", ".join("'" + value.replace("'", "''") + "'" for value in values)
            clauses.append(
                CompiledScope(
                    sql=f"{mapped} IN ({quoted})",
                    scope_role=scope_role,
                    filter_field=filter_field,
                    value_count=len(values),
                )
            )

        return clauses, debug


class QueryCompiler:
    def __init__(self, registry: MetadataRegistry):
        self.registry = registry

    @staticmethod
    def _merge_path_segments(*segments: PathResolution | None) -> PathResolution | None:
        tables: list[str] = []
        edges: list[RelationshipEdge] = []
        total_cost = 0.0

        for segment in segments:
            if not segment:
                return None
            for table in segment.tables:
                if table not in tables:
                    tables.append(table)
            for edge in segment.edges:
                if any(
                    existing.from_table == edge.from_table
                    and existing.to_table == edge.to_table
                    and existing.from_field == edge.from_field
                    and existing.to_field == edge.to_field
                    for existing in edges
                ):
                    continue
                edges.append(edge)
            total_cost += segment.total_cost

        return PathResolution(
            tables=tables,
            edges=edges,
            total_cost=total_cost,
            fanout_risk=sum(1 for table in tables if table.startswith("fact_")) > 1,
        )

    @staticmethod
    def _alias_for_table(table: str, used: dict[str, int]) -> str:
        preferred = {
            "dim_project": "p",
            "dim_contract": "ct",
            "dim_customer": "cu",
            "dim_vendor": "v",
            "dim_asset": "a",
            "dim_work_package": "w",
            "dim_employee": "e",
            "dim_business_unit": "bu",
            "dim_service_type": "st",
            "fact_project_finance": "fp",
            "fact_contract_billing": "fb",
            "fact_work_progress": "wp",
            "fact_purchase_order": "po",
            "fact_manpower": "mp",
            "fact_asset_utilization": "au",
        }
        base = preferred.get(table, "".join(part[0] for part in table.split("_") if part))
        if not base:
            base = "t"
        count = used.get(base, 0)
        used[base] = count + 1
        return base if count == 0 else f"{base}{count + 1}"

    def _resolve_tables_for_metric(
        self,
        metric_spec: MetricSpec,
        dimension_entity: str | None,
        filter_fields: set[str],
    ) -> list[str]:
        needed = {metric_spec.source_table}
        if dimension_entity and dimension_entity in self.registry.entity_by_type:
            needed.add(self.registry.entity_by_type[dimension_entity].table)

        for field_name in filter_fields:
            entity_type = self.registry.dimension_to_entity_type.get(field_name)
            if entity_type and entity_type in self.registry.entity_by_type:
                needed.add(self.registry.entity_by_type[entity_type].table)

        if metric_spec.metric in {"billing_gap", "contract_progress"}:
            needed.add("dim_contract")

        return sorted(needed)

    def _build_join_network(self, base_table: str, needed_tables: list[str], preferred_tables: set[str]) -> PathResolution | None:
        all_tables = [base_table]
        all_edges: list[RelationshipEdge] = []
        total_cost = 0.0

        included = {base_table}
        for target in needed_tables:
            if target in included:
                continue
            best: PathResolution | None = None
            for source in list(included):
                candidate = self.registry.relationship_graph.find_path(
                    source,
                    target,
                    preferred_tables=preferred_tables,
                    prefer_dimension_edges=True,
                    avoid_many_facts=True,
                )
                if candidate and (best is None or candidate.total_cost < best.total_cost):
                    best = candidate
            if not best:
                return None
            for edge in best.edges:
                if any(
                    e.from_table == edge.from_table
                    and e.to_table == edge.to_table
                    and e.from_field == edge.from_field
                    and e.to_field == edge.to_field
                    for e in all_edges
                ):
                    continue
                all_edges.append(edge)
            for table in best.tables:
                included.add(table)
            total_cost += best.total_cost

        ordered_tables = [base_table]
        for edge in all_edges:
            if edge.to_table not in ordered_tables:
                ordered_tables.append(edge.to_table)
        fact_count = sum(1 for table in ordered_tables if table.startswith("fact_"))
        return PathResolution(
            tables=ordered_tables,
            edges=all_edges,
            total_cost=total_cost,
            fanout_risk=fact_count > 1,
        )

    def _build_metric_group_sql(
        self,
        metric_specs: list[MetricSpec],
        dimension_field: str,
        *,
        conversation_context: dict[str, Any] | None,
        for_subquery: bool,
        limit: int,
        order_metric: str | None,
    ) -> tuple[str | None, dict[str, Any]]:
        if not metric_specs:
            return None, {"reason": "no_metrics"}

        dimension_entity = self.registry.dimension_to_entity_type.get(dimension_field)
        dimension_spec = self.registry.entity_by_type.get(dimension_entity or "") if dimension_entity else None

        unsupported = [
            spec.metric
            for spec in metric_specs
            if dimension_entity and dimension_entity not in spec.supported_dimensions
        ]
        if unsupported:
            return None, {
                "reason": "unsupported_dimension_for_metric",
                "dimension": dimension_entity,
                "metrics": unsupported,
            }

        scope_filters = ScopeCompiler._scope_filters_from_context(conversation_context)
        filter_keys = {field_name for field_name, _values, _role in scope_filters}

        needed_tables: set[str] = set()
        for spec in metric_specs:
            needed_tables.update(self._resolve_tables_for_metric(spec, dimension_entity, filter_keys))

        source_table = metric_specs[0].source_table
        network = self._build_join_network(source_table, sorted(needed_tables), preferred_tables={source_table})
        if not network:
            return None, {
                "reason": "join_network_not_found",
                "needed_tables": sorted(needed_tables),
                "metric_sources": sorted({spec.source_table for spec in metric_specs}),
            }

        alias_used: dict[str, int] = {}
        alias_by_table: dict[str, str] = {}
        for table in network.tables:
            alias_by_table[table] = self._alias_for_table(table, alias_used)

        field_expr_map: dict[str, str] = {}
        for spec in self.registry.entities:
            table_alias = alias_by_table.get(spec.table)
            if not table_alias:
                continue
            field_expr_map[spec.id_field] = f"{table_alias}.{spec.id_field}"
            field_expr_map[spec.label_field] = f"{table_alias}.{spec.label_field}"

        select_parts: list[str] = []
        group_parts: list[str] = []
        label_field = ""

        if dimension_spec:
            dim_alias = alias_by_table.get(dimension_spec.table)
            if not dim_alias:
                return None, {
                    "reason": "dimension_alias_missing",
                    "dimension": dimension_entity,
                    "needed_tables": sorted(needed_tables),
                }
            label_field = dimension_spec.label_field
            dim_id_expr = f"{dim_alias}.{dimension_spec.id_field}"
            dim_label_expr = f"{dim_alias}.{dimension_spec.label_field}"
            if for_subquery:
                select_parts.append(f"{dim_id_expr} AS __dim_id")
                group_parts.append(dim_id_expr)
            select_parts.append(f"{dim_label_expr} AS {dimension_spec.label_field}")
            group_parts.append(dim_label_expr)

        for metric_spec in metric_specs:
            src_alias = alias_by_table[metric_spec.source_table]
            expression_kwargs = {
                "src": src_alias,
                "contract": alias_by_table.get("dim_contract", "dc"),
            }
            metric_expr = metric_spec.expression.format(**expression_kwargs)
            select_parts.append(f"{metric_expr} AS {metric_spec.metric}")

        base_alias = alias_by_table[source_table]
        from_sql = f"FROM {source_table} {base_alias}"
        join_sql_parts = [
            f"JOIN {edge.to_table} {alias_by_table[edge.to_table]} ON {alias_by_table[edge.from_table]}.{edge.from_field} = {alias_by_table[edge.to_table]}.{edge.to_field}"
            for edge in network.edges
        ]

        compiled_scopes, scope_debug = ScopeCompiler.compile(conversation_context, field_expr_map)
        where_sql = ""
        if compiled_scopes:
            where_sql = " WHERE " + " AND ".join(item.sql for item in compiled_scopes)

        sql = f"SELECT {', '.join(select_parts)} {from_sql} {' '.join(join_sql_parts)}{where_sql}"
        if group_parts:
            sql += f" GROUP BY {', '.join(group_parts)}"

        if not for_subquery:
            available_metrics = {spec.metric for spec in metric_specs}
            selected_order_metric = order_metric if order_metric in available_metrics else metric_specs[0].metric
            sql += f" ORDER BY {selected_order_metric} DESC LIMIT {max(1, min(100, int(limit)))}"

        return sql.strip(), {
            "metric_source": source_table,
            "join_path": network.tables,
            "fanout_risk": network.fanout_risk,
            "filters_applied": scope_debug,
            "dimension_label_field": label_field,
            "metrics": [spec.metric for spec in metric_specs],
        }

    def compile_relationship_lookup(
        self,
        source_entity_type: str,
        target_entity_type: str,
        conversation_context: dict[str, Any] | None,
        limit: int,
    ) -> tuple[str | None, dict[str, Any]]:
        source_spec = self.registry.entity_by_type.get(source_entity_type)
        target_spec = self.registry.entity_by_type.get(target_entity_type)
        if not source_spec or not target_spec:
            return None, {"reason": "unknown_entity"}

        path: PathResolution | None = None
        if target_entity_type == "employee" and source_entity_type in {"project", "contract"}:
            bridge_to_manpower = self.registry.relationship_graph.find_path(
                source_spec.table,
                "fact_manpower",
                preferred_tables={source_spec.table, "fact_manpower"},
                prefer_dimension_edges=False,
            )
            manpower_to_employee = self.registry.relationship_graph.find_path(
                "fact_manpower",
                target_spec.table,
                preferred_tables={"fact_manpower", target_spec.table},
                prefer_dimension_edges=False,
            )
            path = self._merge_path_segments(bridge_to_manpower, manpower_to_employee)

        if not path:
            path = self.registry.relationship_graph.find_path(
                source_spec.table,
                target_spec.table,
                preferred_tables={source_spec.table, target_spec.table},
            )
        if not path:
            return None, {"reason": "path_not_found"}

        alias_used: dict[str, int] = {}
        alias_by_table: dict[str, str] = {}
        for table in path.tables:
            alias_by_table[table] = self._alias_for_table(table, alias_used)

        field_expr_map: dict[str, str] = {}
        for spec in self.registry.entities:
            table_alias = alias_by_table.get(spec.table)
            if not table_alias:
                continue
            field_expr_map[spec.id_field] = f"{table_alias}.{spec.id_field}"
            field_expr_map[spec.label_field] = f"{table_alias}.{spec.label_field}"

        compiled_scopes, scope_debug = ScopeCompiler.compile(conversation_context, field_expr_map)
        where_sql = ""
        if compiled_scopes:
            where_sql = " WHERE " + " AND ".join(item.sql for item in compiled_scopes)

        source_alias = alias_by_table[source_spec.table]
        target_alias = alias_by_table[target_spec.table]

        from_sql = f"FROM {source_spec.table} {source_alias}"
        join_sql_parts: list[str] = []
        for edge in path.edges:
            from_alias = alias_by_table[edge.from_table]
            to_alias = alias_by_table[edge.to_table]
            join_sql_parts.append(
                f"JOIN {edge.to_table} {to_alias} ON {from_alias}.{edge.from_field} = {to_alias}.{edge.to_field}"
            )

        sql = (
            f"SELECT {source_alias}.{source_spec.label_field} AS {source_spec.label_field}, "
            f"{target_alias}.{target_spec.label_field} AS {target_spec.label_field} "
            f"{from_sql} {' '.join(join_sql_parts)}"
            f"{where_sql} "
            f"GROUP BY {source_alias}.{source_spec.label_field}, {target_alias}.{target_spec.label_field} "
            f"ORDER BY {source_alias}.{source_spec.label_field} ASC, {target_alias}.{target_spec.label_field} ASC "
            f"LIMIT {max(1, min(100, int(limit)))}"
        )

        return sql, {
            "join_path": path.tables,
            "fanout_risk": path.fanout_risk,
            "filters_applied": scope_debug,
        }

    def compile_metric_query(
        self,
        metric: str | list[str],
        dimension_field: str,
        *,
        limit: int,
        conversation_context: dict[str, Any] | None = None,
        order_metric: str | None = None,
    ) -> tuple[str | None, dict[str, Any]]:
        # Guard: QUERY_COMPILER only knows heavy_industry metrics. For non-heavy
        # templates, return None so the caller falls through to the template-aware
        # LLM path. This prevents silent emission of SQL against tables that don't
        # exist in other templates (e.g. fact_project_finance for commerce_logistics).
        try:
            from metric_registry import get_current_org_template
            if get_current_org_template() != "heavy_industry":
                return None, {"reason": "query_compiler_heavy_only", "template": get_current_org_template()}
        except Exception:
            pass  # If import fails (e.g. in tests), allow through

        metric_names_raw = [metric] if isinstance(metric, str) else list(metric or [])
        metric_names: list[str] = []
        for name in metric_names_raw:
            cleaned = str(name).strip()
            if cleaned and cleaned not in metric_names:
                metric_names.append(cleaned)
        if not metric_names:
            return None, {"reason": "metric_not_supported"}

        metric_specs: list[MetricSpec] = []
        unsupported: list[str] = []
        for name in metric_names:
            spec = self.registry.metric_by_name.get(name)
            if not spec:
                unsupported.append(name)
            else:
                metric_specs.append(spec)
        if unsupported:
            return None, {"reason": "metric_not_supported", "metrics": unsupported}

        by_source: dict[str, list[MetricSpec]] = {}
        for spec in metric_specs:
            by_source.setdefault(spec.source_table, []).append(spec)

        if len(by_source) == 1:
            single_sql, single_debug = self._build_metric_group_sql(
                metric_specs=metric_specs,
                dimension_field=dimension_field,
                conversation_context=conversation_context,
                for_subquery=False,
                limit=limit,
                order_metric=order_metric if order_metric in metric_names else metric_names[0],
            )
            if single_sql:
                return single_sql, single_debug
            return None, single_debug

        dimension_entity = self.registry.dimension_to_entity_type.get(dimension_field)
        dimension_spec = self.registry.entity_by_type.get(dimension_entity or "") if dimension_entity else None
        if not dimension_spec:
            return None, {
                "reason": "multi_source_requires_dimension",
                "metrics": metric_names,
            }

        subqueries: list[tuple[str, str, list[str], dict[str, Any]]] = []
        for idx, source_table in enumerate(sorted(by_source.keys())):
            specs = by_source[source_table]
            subquery_sql, debug = self._build_metric_group_sql(
                metric_specs=specs,
                dimension_field=dimension_field,
                conversation_context=conversation_context,
                for_subquery=True,
                limit=limit,
                order_metric=None,
            )
            if not subquery_sql:
                return None, debug
            alias = f"s{idx}"
            subqueries.append((alias, subquery_sql, [spec.metric for spec in specs], debug))

        base_alias, base_sql, _base_metrics, _base_debug = subqueries[0]
        select_parts = [f"{base_alias}.{dimension_spec.label_field} AS {dimension_spec.label_field}"]
        for metric_name in metric_names:
            metric_alias = "0"
            for alias, _sql, metric_list, _debug in subqueries:
                if metric_name in metric_list:
                    metric_alias = f"COALESCE({alias}.{metric_name}, 0)"
                    break
            select_parts.append(f"{metric_alias} AS {metric_name}")

        sql_parts = [f"SELECT {', '.join(select_parts)}", f"FROM ({base_sql}) {base_alias}"]
        for alias, subquery_sql, _metric_list, _debug in subqueries[1:]:
            sql_parts.append(f"LEFT JOIN ({subquery_sql}) {alias} ON {base_alias}.__dim_id = {alias}.__dim_id")

        selected_order_metric = order_metric if order_metric in metric_names else metric_names[0]
        sql_parts.append(f"ORDER BY {selected_order_metric} DESC LIMIT {max(1, min(100, int(limit)))}")

        debug_payload: dict[str, Any] = {
            "metric_source": sorted(by_source.keys()),
            "join_path": sorted({table for _a, _s, _m, d in subqueries for table in d.get("join_path", [])}),
            "fanout_risk": len(by_source) > 1,
            "filters_applied": [
                item
                for _a, _s, _m, d in subqueries
                for item in (d.get("filters_applied") or [])
            ],
            "subqueries": len(subqueries),
        }
        return " ".join(sql_parts), debug_payload


REGISTRY = MetadataRegistry()
QUERY_COMPILER = QueryCompiler(REGISTRY)
