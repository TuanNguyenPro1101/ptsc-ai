from llm import generate_insight as llm_generate_insight
from llm import generate_structured_output
from schemas import InsightResponse, ChartConfig, ChartSelection, ActionItem
from semantic import field_label, field_labels
from config import settings
from cache import get_named_cache, set_named_cache
from pathlib import Path
from units import (
  CURRENCY_COLUMNS,
  RATIO_COLUMNS,
  build_unit_metadata,
  format_value_for_column,
  metric_family_for_column,
)
from metric_registry import allowed_metric_names, get_current_org_template
from confidence import compute_confidence
import number_gate
from prompts.charts import CHART_PROMPT_VERSION, CHART_SYSTEM_PROMPT  # noqa: F401
from prompts.insight import (  # noqa: F401
    INSIGHT_EVIDENCE_APPEND,
    INSIGHT_PROMPT_VERSION,
    INSIGHT_SYSTEM_PROMPT,
)
from chart_story import build_story
import json
import re
from typing import Any

DEFAULT_CHART_COLORS = ["#1E3A5F", "#F59E0B", "#3B82F6", "#22C55E", "#EF4444"]
ALLOWED_CHART_TYPES = {"line", "bar", "pie", "combo", "area"}
DECLARED_METRIC_NAMES = {str(name).strip().lower() for name in allowed_metric_names()}

COMPLEX_ANALYSIS_PATTERN = re.compile(
  r"(nguyen\s*nhan|nguyên\s*nhân|tai\s*sao|tại\s*sao|vi\s*sao|vì\s*sao|du\s*bao|dự\s*báo|kich\s*ban|kịch\s*bản|"
  r"rui\s*ro|rủi\s*ro|anomaly|bất\s*thường|explain|why|cause)",
  flags=re.IGNORECASE,
)


def _replace_technical_field_names(text: str, labels_map: dict[str, str]) -> str:
  normalized = str(text or "")
  if not normalized:
    return normalized

  # Replace longer keys first to avoid partial overlap replacements.
  for key in sorted(labels_map.keys(), key=len, reverse=True):
    label = labels_map.get(key, key)
    if not key or not label or key == label:
      continue
    suffix = label[len(key):] if label.lower().startswith(key.lower()) else ""
    pattern = rf"(?<![A-Za-z0-9_]){re.escape(key)}"
    if suffix:
      pattern += rf"(?:{re.escape(suffix)})?"
    pattern += r"(?![A-Za-z0-9_])"
    normalized = re.sub(pattern, label, normalized, flags=re.IGNORECASE)
  normalized = _replace_unknown_field_tokens(normalized)
  return normalized


FIELD_TOKEN_ALIASES = {
  "actual_progress": "tiến độ thực tế",
  "planned_progress": "tiến độ kế hoạch",
  "billing_gap": "giá trị chưa thanh toán",
  "contract_progress": "tiến độ hợp đồng",
  "project_progress": "tiến độ dự án",
  "revenue_share_pct": "tỷ trọng doanh thu",
}


def _replace_unknown_field_tokens(text: str) -> str:
  normalized = str(text or "")
  if not normalized:
    return normalized

  def _replace_sql_wrapper(match: re.Match[str]) -> str:
    fn = str(match.group(1) or "").strip().lower()
    raw_token = str(match.group(2) or "").strip().lower()
    base_label = FIELD_TOKEN_ALIASES.get(raw_token, field_label(raw_token))
    agg_label = {
      "avg": "trung bình",
      "sum": "tổng",
      "min": "thấp nhất",
      "max": "cao nhất",
      "count": "số lượng",
    }.get(fn, fn.upper())
    return f"{agg_label} {base_label}".strip()

  normalized = re.sub(
    r"\b(AVG|SUM|MIN|MAX|COUNT)\s*\(?\s*([a-z][a-z0-9_]+)\s*\)?",
    _replace_sql_wrapper,
    normalized,
    flags=re.IGNORECASE,
  )

  def _replace_field_token(match: re.Match[str]) -> str:
    raw_token = str(match.group(0) or "").strip().lower()
    if raw_token.endswith("_id") or raw_token.endswith("_code"):
      return match.group(0)
    label = FIELD_TOKEN_ALIASES.get(raw_token, field_label(raw_token))
    return label if label and label != raw_token else match.group(0)

  return re.sub(r"\b[a-z][a-z0-9]+(?:_[a-z0-9]+)+\b", _replace_field_token, normalized)


def _number_pattern(value: float) -> str:
  fixed = f"{value:.2f}"
  trimmed = fixed.rstrip("0").rstrip(".")
  candidates = {fixed, trimmed, fixed.replace(".", ","), trimmed.replace(".", ",")}
  return r"(?:%s)" % "|".join(re.escape(item) for item in sorted(candidates, key=len, reverse=True) if item)


def _sanitize_unit_text(text: str, rows: list[dict[str, Any]], columns: list[str]) -> str:
  output = str(text or "")
  if not output or not rows or not columns:
    return output

  for column in columns:
    if metric_family_for_column(column) != "currency_vnd":
      continue
    seen_values: set[float] = set()
    for row in rows[:50]:
      value = _coerce_number(row.get(column))
      if value is None:
        continue
      rounded = round(float(value), 2)
      if rounded in seen_values:
        continue
      seen_values.add(rounded)
      correct = format_value_for_column(column, value)
      abs_value = abs(value)
      wrong_candidates: list[tuple[float, str]] = []
      if abs_value >= 1_000_000_000:
        wrong_candidates.append((value / 1_000_000_000, "triệu"))
      elif abs_value >= 1_000_000:
        wrong_candidates.append((value / 1_000_000, "tỷ"))
      elif abs_value >= 1_000:
        wrong_candidates.extend([(value / 1_000, "triệu"), (value / 1_000, "tỷ")])
      for scaled, wrong_unit in wrong_candidates:
        pattern = rf"{_number_pattern(scaled)}\s*{wrong_unit}(?:\s*đồng)?"
        output = re.sub(pattern, correct, output, flags=re.IGNORECASE)
  return output


def _format_plain_currency(value: float) -> str:
  return f"{value:,.2f}"


def _format_plain_decimal(value: float, max_decimals: int = 2) -> str:
  text = f"{value:,.{max_decimals}f}"
  return text.rstrip("0").rstrip(".")


def _format_plain_percent(value: float) -> str:
  percent_value = value if abs(value) > 1.5 else value * 100
  return f"{_format_plain_decimal(percent_value, 2)}%"


def _format_plain_percentage(value: float) -> str:
  return f"{_format_plain_decimal(value, 2)}%"


def _raw_number_variants(value: float) -> list[str]:
  variants: set[str] = set()

  def _add_localized_pair(text: str) -> None:
    if not text:
      return
    variants.add(text)
    if "," not in text:
      variants.add(text.replace(".", ","))
    if "." in text or "," in text:
      localized = text.replace(",", "_").replace(".", ",").replace("_", ".")
      variants.add(localized)

  precision_range = range(0, 1) if float(value).is_integer() else range(1, 5)
  for precision in precision_range:
    fixed = f"{value:.{precision}f}"
    _add_localized_pair(fixed)
    trimmed = fixed.rstrip("0").rstrip(".")
    # Avoid ultra-short rounded integer variants from non-integer decimals
    # (e.g. 0.9604 -> "1"), which can match prefixes of nearby currencies.
    if trimmed and not (
      abs(value) > 0
      and float(value) != float(trimmed)
      and re.fullmatch(r"-?\d+", trimmed)
    ) and not (trimmed in {"0", "-0"} and abs(value) > 0):
      _add_localized_pair(trimmed)
    grouped = f"{value:,.{precision}f}"
    _add_localized_pair(grouped)
    grouped_trimmed = grouped.rstrip("0").rstrip(".")
    grouped_trimmed = grouped_trimmed.rstrip(",") if grouped_trimmed.endswith(",") else grouped_trimmed
    if grouped_trimmed and not (
      abs(value) > 0
      and re.fullmatch(r"-?\d+", grouped_trimmed.replace(",", ""))
      and float(value) != float(grouped_trimmed.replace(",", ""))
    ):
      _add_localized_pair(grouped_trimmed)
  _add_localized_pair(str(value))
  _add_localized_pair(repr(float(value)))
  return sorted((item for item in variants if item), key=len, reverse=True)


def _replace_exact_numeric_mentions(text: str, raw_value: float, replacement: str, *, consume_percent: bool = False) -> str:
  output = str(text or "")
  for variant in _raw_number_variants(raw_value):
    suffix = r"(?:\s*%)?" if consume_percent else r"(?!\s*%)"
    # Do not match inside larger numeric tokens (e.g. matching a fragment inside
    # "10.2514"), while still allowing normal punctuation after the number.
    pattern = rf"(?<![0-9.]){re.escape(variant)}{suffix}(?![0-9])"
    output = re.sub(pattern, replacement, output)
  return output


# Count-family columns are chartable only when they read as a real measure: the
# name carries a quantity/measure token (matched as a substring so qty_on_hand,
# total_units, lead_time_days all qualify regardless of prefix/suffix) or it's a
# known dimensionless KPI. Keeps "OEE/downtime/inventory by X" charts working
# without admitting arbitrary unknown numerics (e.g. a stray "mystery_metric").
_KNOWN_BARE_METRICS = {"oee", "availability", "performance", "quality_rate", "yield_rate", "utilization"}
_COUNT_MEASURE_SUFFIXES = (
    "count", "counts", "qty", "quantity", "quantities", "hour", "hours",
    "day", "days", "minute", "minutes", "booking", "bookings", "delivery",
    "deliveries", "shipment", "shipments", "incident", "incidents", "item",
    "items", "turnover", "score", "index", "runtime", "repair", "occupancy",
    "occupancies", "man_day", "man_days", "unit", "units",
)
_COUNT_MEASURE_SPECIAL_SUFFIXES = ("_on_hand", "_reserved", "_wip", "_available")


def _is_count_family_measure_name(normalized: str) -> bool:
  if not normalized:
    return False
  if normalized in _KNOWN_BARE_METRICS:
    return True
  if normalized.startswith(("count_", "qty_")):
    return True
  if any(normalized.endswith(f"_{suffix}") for suffix in _COUNT_MEASURE_SUFFIXES):
    return True
  if normalized.startswith("total_") and any(normalized.endswith(f"_{suffix}") for suffix in _COUNT_MEASURE_SUFFIXES):
    return True
  if any(normalized.endswith(suffix) for suffix in _COUNT_MEASURE_SPECIAL_SUFFIXES):
    return True
  return False


def _has_declared_metric_unit(metric_key: str) -> bool:
  normalized = str(metric_key or "").strip().lower()
  if not normalized:
    return False
  if normalized in DECLARED_METRIC_NAMES:
    return True
  if normalized in CURRENCY_COLUMNS or normalized in RATIO_COLUMNS:
    return True
  if normalized.endswith("_count") or normalized.startswith("count_"):
    return True
  if normalized in {"active_contracts", "active_contracts_feb", "active_contracts_mar"}:
    return True
  # Reconcile with the family classifier: the narrow exact-match sets above miss
  # real measures its substring/suffix rules already recognize — e.g. sales_revenue
  # / product_sales_revenue (currency via "revenue") and gross_margin_pct (pct).
  # Silently dropping these excluded them from charts (prod: "top khách hàng theo
  # doanh thu" plotted order_count instead of revenue).
  family = metric_family_for_column(normalized)
  if family in {"currency_vnd", "ratio", "percentage"}:
    return True
  if family == "identifier":  # e.g. order_id — never a chartable measure
    return False
  # Count-family bare measures: accept explicit quantity/measure shapes
  # (downtime_hours, qty_on_hand, total_units, lead_time_days, …) or a known
  # dimensionless KPI (oee/availability/...). A raw substring match is too broad:
  # it silently admits dimensions like unit_price / order_type_code because they
  # merely contain "unit"/"order".
  if _is_count_family_measure_name(normalized):
    return True
  return False


def _format_raw_numeric_text(text: str, rows: list[dict[str, Any]], columns: list[str]) -> str:
  output = str(text or "")
  if not output:
    return output

  seen: set[tuple[str, float]] = set()
  for column in columns:
    family = metric_family_for_column(column)
    if family not in {"currency_vnd", "ratio", "percentage"}:
      continue
    for row in rows[:50]:
      value = _coerce_number(row.get(column))
      if value is None:
        continue
      marker = (family, round(float(value), 6))
      if marker in seen:
        continue
      seen.add(marker)
      if family == "currency_vnd":
        output = _replace_exact_numeric_mentions(output, value, _format_plain_currency(value))
      elif family == "ratio":
        output = _replace_exact_numeric_mentions(output, value, _format_plain_percent(value), consume_percent=True)
      elif family == "percentage":
        output = _replace_exact_numeric_mentions(output, value, _format_plain_percentage(value), consume_percent=True)

  # LLMs sometimes mention computed currency deltas/ranges that are not present
  # as columns in the row payload. Format only large ungrouped numerals so IDs,
  # years, and customer suffixes remain untouched.
  def _format_large_match(match: re.Match[str]) -> str:
    raw = match.group(0)
    prefix_match = re.search(r"([A-Za-z][A-Za-z0-9_-]{0,12})\s+$", match.string[: match.start()])
    if prefix_match:
      prefix = prefix_match.group(1)
      if prefix.isupper() or prefix.lower() in {"hd", "cust", "cus", "prj", "proj", "contract"}:
        return raw
    window_start = max(0, match.start() - 48)
    window_end = min(len(match.string), match.end() + 48)
    context = match.string[window_start:window_end].lower()
    if not re.search(
      r"(doanh\s*thu|chi\s*phí|lợi\s*nhuận|billing|công\s*nợ|giá\s*trị|chênh\s*lệch|thấp\s*hơn|cao\s*hơn|từ|đến|dao\s*động)",
      context,
      flags=re.IGNORECASE,
    ):
      return raw
    try:
      value = float(raw)
    except ValueError:
      return raw
    if abs(value) < 10_000:
      return raw
    decimals = len(raw.split(".", 1)[1]) if "." in raw else 0
    precision = min(max(decimals, 0), 2)
    return f"{value:,.{precision}f}"

  return re.sub(r"(?<![A-Za-z0-9_,.-])-?\d{5,}(?:\.\d+)?(?![A-Za-z0-9_])", _format_large_match, output)


def _sanitize_insight_text_payload(
  payload: dict[str, Any],
  labels_map: dict[str, str],
  rows: list[dict[str, Any]] | None = None,
  columns: list[str] | None = None,
) -> dict[str, Any]:
  if not isinstance(payload, dict) or not labels_map:
    return payload
  rows = rows or []
  columns = columns or []

  for key in ("summary",):
    if isinstance(payload.get(key), str):
      payload[key] = _format_raw_numeric_text(
        _sanitize_unit_text(_replace_technical_field_names(payload[key], labels_map), rows, columns),
        rows,
        columns,
      )

  for key in ("trends", "anomalies", "causes"):
    items = payload.get(key)
    if isinstance(items, list):
      payload[key] = [
        _format_raw_numeric_text(
          _sanitize_unit_text(_replace_technical_field_names(item, labels_map), rows, columns),
          rows,
          columns,
        ) if isinstance(item, str) else item
        for item in items
      ]

  actions = payload.get("actions")
  if isinstance(actions, list):
    for action in actions:
      if isinstance(action, dict) and isinstance(action.get("title"), str):
        action["title"] = _format_raw_numeric_text(
          _sanitize_unit_text(_replace_technical_field_names(action["title"], labels_map), rows, columns),
          rows,
          columns,
        )

  return payload


def _numeric_columns(rows: list[dict[str, Any]], columns: list[str]) -> list[str]:
  return [col for col in columns if any(isinstance(row.get(col), (int, float)) for row in rows)]


def _build_generation_cache_key(
  *,
  namespace: str,
  question: str,
  sql: str,
  rows: list[dict[str, Any]],
  columns: list[str],
  tables: list[str],
  force_mode: str,
  prompt_version: str,
  persona_id: str = "",
  persona_version: str = "",
) -> dict[str, Any]:
  compact_rows = rows[: min(30, len(rows))]
  return {
    "namespace": namespace,
    "prompt_version": prompt_version,
    "question": question.strip(),
    "sql": sql.strip(),
    "columns": columns,
    "tables": sorted(set(str(t).strip().lower() for t in tables if str(t).strip())),
    "rows": compact_rows,
    "force_mode": force_mode,
    "persona_id": persona_id,
    "persona_version": persona_version,
  }


def _build_evidence_facts(question: str, rows: list[dict[str, Any]], columns: list[str]) -> list[str]:
  if not rows or not columns:
    return []
  facts: list[str] = []
  q = (question or "").lower()
  numeric_cols = _numeric_columns(rows, columns)
  if not numeric_cols:
    return facts

  if {"revenue_feb", "revenue_mar", "active_contracts_feb", "active_contracts_mar"}.issubset(set(columns)):
    r = rows[0]
    rev_feb = _coerce_number(r.get("revenue_feb")) or 0.0
    rev_mar = _coerce_number(r.get("revenue_mar")) or 0.0
    c_feb = _coerce_number(r.get("active_contracts_feb")) or 0.0
    c_mar = _coerce_number(r.get("active_contracts_mar")) or 0.0
    facts.append(f"Doanh thu thang 2={_format_value_for_column('revenue', rev_feb)}, thang 3={_format_value_for_column('revenue', rev_mar)}.")
    facts.append(f"So hop dong active thang 2={int(c_feb)}, thang 3={int(c_mar)}.")
    driver = str(r.get("top_negative_driver_project", "") or "").strip()
    delta = _coerce_number(r.get("top_negative_driver_delta"))
    if driver and delta is not None:
      facts.append(f"Du an giam manh nhat: {driver} ({_format_value_for_column('revenue', delta)}).")

  if {"section", "item_name", "metric_value"}.issubset(set(columns)):
    sections = [str(row.get("section", "")).strip().lower() for row in rows]
    facts.append(f"Cau truc bao cao gom: {', '.join(sorted(set(sections)))}.")
    top_projects = [str(row.get("item_name", "")).strip() for row in rows if str(row.get("section", "")).strip().lower() == "top_project"]
    if top_projects:
      facts.append(f"Top du an noi bat: {', '.join(top_projects[:3])}.")

  first_num = numeric_cols[0]
  values = [_coerce_number(r.get(first_num)) for r in rows]
  values = [v for v in values if v is not None]
  if values:
    facts.append(f"{field_label(first_num)} min={_format_value_for_column(first_num, min(values))}, max={_format_value_for_column(first_num, max(values))}.")
  if "risk" in q:
    risk_cols = [c for c in columns if "risk" in c.lower()]
    if risk_cols:
      rc = risk_cols[0]
      rv = [_coerce_number(r.get(rc)) for r in rows]
      rv = [v for v in rv if v is not None]
      if rv:
        facts.append(f"Muc do rui ro ({field_label(rc)}) dao dong {_format_value_for_column(rc, min(rv))} den {_format_value_for_column(rc, max(rv))}.")
  return facts[:8]


def _unit_render_rule(family: str) -> str:
  normalized = str(family or "").strip().lower()
  if normalized == "currency_vnd":
    return "Giữ nguyên số gốc, thêm dấu phân tách hàng nghìn, không thêm % và không tự đổi sang triệu/tỷ."
  if normalized == "ratio":
    return "Nếu raw_value ở dạng 0-1 thì nhân 100 và thêm %; nếu đã ở thang phần trăm thì giữ nguyên và thêm %."
  if normalized == "percentage":
    return "Giữ nguyên thang phần trăm và thêm %; không nhân thêm 100."
  if normalized == "identifier":
    return "Giữ nguyên chuỗi gốc, không format như số tiền, %, hay số đếm."
  if normalized == "text":
    return "Giữ nguyên văn bản gốc."
  return "Hiển thị như số đếm, không thêm đơn vị tiền và không thêm %."


def _build_prompt_unit_metadata(
  rows: list[dict[str, Any]],
  columns: list[str],
  labels_map: dict[str, str],
) -> dict[str, dict[str, Any]]:
  metadata = build_unit_metadata(rows, columns)
  prompt_metadata: dict[str, dict[str, Any]] = {}
  for column, unit in metadata.items():
    prompt_metadata[column] = {
      "label": labels_map.get(column, field_label(column)),
      "family": unit.family,
      "raw_example": unit.raw_value,
      "raw_text_example": unit.raw_text,
      "display_example": unit.display_value,
      "raw_display_example": unit.raw_display_value,
      "unit": unit.unit,
      "scale": unit.scale,
      "precision": unit.precision,
      "already_scaled": unit.already_scaled,
      "render_rule": _unit_render_rule(unit.family),
    }
  return prompt_metadata


def _fact_display_value(column: str, value: Any) -> str:
  return build_unit_metadata([{column: value}], [column])[column].raw_display_value


def _build_typed_facts(
  rows: list[dict[str, Any]],
  columns: list[str],
  labels_map: dict[str, str],
) -> list[dict[str, Any]]:
  if not rows or not columns:
    return []

  numeric_cols = _numeric_columns(rows, columns)
  dimension_column = _pick_dimension_column(columns, rows, numeric_cols)
  prioritized_metrics: list[str] = []
  primary_metric = _pick_primary_metric(numeric_cols)
  if primary_metric:
    prioritized_metrics.append(primary_metric)
  prioritized_metrics.extend(col for col in numeric_cols if col not in prioritized_metrics)
  prioritized_metrics = prioritized_metrics[:3]

  facts: list[dict[str, Any]] = []
  for row_rank, row in enumerate(rows[:5], start=1):
    subject_value = str(row.get(dimension_column, "")).strip() or f"Dòng {row_rank}"
    for metric in prioritized_metrics:
      raw_value = _coerce_number(row.get(metric))
      if raw_value is None:
        continue
      fact_display = _fact_display_value(metric, raw_value)
      facts.append(
        {
          "fact_type": "row_metric",
          "row_rank": row_rank,
          "subject_column": dimension_column,
          "subject_label": labels_map.get(dimension_column, field_label(dimension_column)),
          "subject_value": subject_value,
          "metric_column": metric,
          "metric_label": labels_map.get(metric, field_label(metric)),
          "metric_family": metric_family_for_column(metric),
          "raw_value": raw_value,
          "display_value": fact_display,
        }
      )
  return facts[:15]


def _build_derived_facts(
  question: str,
  rows: list[dict[str, Any]],
  columns: list[str],
  labels_map: dict[str, str],
  computed_metrics: dict[str, Any],
) -> list[dict[str, Any]]:
  if not rows or not columns:
    return []

  numeric_cols = _numeric_columns(rows, columns)
  metric_column = _pick_primary_metric(numeric_cols, question=question)
  dimension_column = _pick_dimension_column(columns, rows, numeric_cols)
  if not metric_column or not dimension_column:
    return []

  points: list[tuple[str, float]] = []
  for row in rows:
    value = _coerce_number(row.get(metric_column))
    name = str(row.get(dimension_column, "")).strip()
    if value is None or not name:
      continue
    points.append((name, value))

  if not points:
    return []

  facts: list[dict[str, Any]] = []
  sorted_points = sorted(points, key=lambda item: item[1], reverse=True)
  top_name, top_value = sorted_points[0]
  low_name, low_value = sorted_points[-1]
  metric_label = labels_map.get(metric_column, field_label(metric_column))
  metric_family = metric_family_for_column(metric_column)

  facts.append(
    {
      "fact_type": "range",
      "metric_column": metric_column,
      "metric_label": metric_label,
      "metric_family": metric_family,
      "max_subject": top_name,
      "max_value_raw": top_value,
      "max_value_display": _fact_display_value(metric_column, top_value),
      "min_subject": low_name,
      "min_value_raw": low_value,
      "min_value_display": _fact_display_value(metric_column, low_value),
    }
  )

  if len(sorted_points) >= 2:
    runner_name, runner_value = sorted_points[1]
    delta_value = top_value - runner_value
    pct_delta = (delta_value / abs(runner_value) * 100.0) if runner_value else 0.0
    facts.append(
      {
        "fact_type": "pair_comparison",
        "metric_column": metric_column,
        "metric_label": metric_label,
        "metric_family": metric_family,
        "left_subject": top_name,
        "right_subject": runner_name,
        "delta_raw": delta_value,
        "delta_display": _fact_display_value(metric_column, delta_value),
        "delta_pct_raw": pct_delta,
        "delta_pct_display": _format_plain_percentage(pct_delta),
      }
    )

  if len(sorted_points) >= 2 and top_name != low_name:
    spread_value = top_value - low_value
    spread_pct = (spread_value / abs(low_value) * 100.0) if low_value else 0.0
    facts.append(
      {
        "fact_type": "pair_comparison",
        "metric_column": metric_column,
        "metric_label": metric_label,
        "metric_family": metric_family,
        "left_subject": top_name,
        "right_subject": low_name,
        "delta_raw": spread_value,
        "delta_display": _fact_display_value(metric_column, spread_value),
        "delta_pct_raw": spread_pct,
        "delta_pct_display": _format_plain_percentage(spread_pct),
      }
    )

  top_share = _coerce_number(computed_metrics.get("top_item_share_percent"))
  if top_share is not None:
    facts.append(
      {
        "fact_type": "share",
        "subject": str(computed_metrics.get("top_item_name", "")).strip() or top_name,
        "metric_column": metric_column,
        "metric_label": metric_label,
        "metric_family": "percentage",
        "raw_value": top_share,
        "display_value": _format_plain_percentage(top_share),
      }
    )

  if {"revenue_feb", "revenue_mar"}.issubset(set(columns)):
    first_row = rows[0]
    revenue_feb = _coerce_number(first_row.get("revenue_feb"))
    revenue_mar = _coerce_number(first_row.get("revenue_mar"))
    if revenue_feb is not None and revenue_mar is not None:
      delta = revenue_mar - revenue_feb
      delta_pct = ((delta / abs(revenue_feb)) * 100.0) if revenue_feb else 0.0
      facts.append(
        {
          "fact_type": "period_delta",
          "metric_column": "revenue",
          "metric_label": labels_map.get("revenue", field_label("revenue")),
          "metric_family": "currency_vnd",
          "left_subject": "tháng 3",
          "right_subject": "tháng 2",
          "delta_raw": delta,
          "delta_display": _fact_display_value("revenue", delta),
          "delta_pct_raw": delta_pct,
          "delta_pct_display": _format_plain_percentage(delta_pct),
        }
      )

  return facts[:8]


def _build_fact_numeric_catalog(
  typed_facts: list[dict[str, Any]],
  derived_facts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
  catalog: list[dict[str, Any]] = []
  seen: set[tuple[str, float, str]] = set()

  def _append_fact(family: str, raw_value: Any, display_value: Any) -> None:
    numeric = _coerce_number(raw_value)
    text = str(display_value or "").strip()
    if numeric is None or not text:
      return
    key = (family, round(float(numeric), 6), text)
    if key in seen:
      return
    seen.add(key)
    catalog.append({"family": family, "raw_value": numeric, "display_value": text})

  for fact in typed_facts:
    _append_fact(str(fact.get("metric_family", "")), fact.get("raw_value"), fact.get("display_value"))

  for fact in derived_facts:
    fact_type = str(fact.get("fact_type", "")).strip().lower()
    if fact_type == "pair_comparison" or fact_type == "period_delta":
      _append_fact(str(fact.get("metric_family", "")), fact.get("delta_raw"), fact.get("delta_display"))
      _append_fact("percentage", fact.get("delta_pct_raw"), fact.get("delta_pct_display"))
    elif fact_type == "share":
      _append_fact("percentage", fact.get("raw_value"), fact.get("display_value"))
    elif fact_type == "range":
      _append_fact(str(fact.get("metric_family", "")), fact.get("max_value_raw"), fact.get("max_value_display"))
      _append_fact(str(fact.get("metric_family", "")), fact.get("min_value_raw"), fact.get("min_value_display"))

  return catalog


def _lint_numeric_fact_mentions(text: str, fact_catalog: list[dict[str, Any]]) -> str:
  output = str(text or "")
  if not output:
    return output
  for fact in fact_catalog:
    family = str(fact.get("family", "")).strip().lower()
    raw_value = _coerce_number(fact.get("raw_value"))
    display_value = str(fact.get("display_value", "")).strip()
    if raw_value is None or not display_value:
      continue
    if family == "currency_vnd":
      output = _replace_exact_numeric_mentions(output, raw_value, display_value)
    elif family == "ratio":
      output = _replace_exact_numeric_mentions(output, raw_value, display_value, consume_percent=True)
    elif family == "percentage":
      output = _replace_exact_numeric_mentions(output, raw_value, display_value, consume_percent=True)
    elif family == "count":
      output = _replace_exact_numeric_mentions(output, raw_value, display_value)
  return output


COMPARISON_SIGNAL_PATTERN = re.compile(
  r"(cao\s+hơn|thấp\s+hơn|chênh\s*lệch|nhiều\s+hơn|ít\s+hơn|vượt|kém)",
  flags=re.IGNORECASE,
)


def _parse_localized_number_token(token: str) -> float | None:
  raw = str(token or "").strip()
  if not raw:
    return None
  normalized = raw.replace("%", "").replace(" ", "")
  if "," in normalized and "." in normalized:
    if normalized.rfind(",") > normalized.rfind("."):
      normalized = normalized.replace(".", "").replace(",", ".")
    else:
      normalized = normalized.replace(",", "")
  elif "," in normalized:
    parts = normalized.split(",")
    if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and parts[0].isdigit()):
      normalized = normalized.replace(",", "")
    else:
      normalized = normalized.replace(",", ".")
  try:
    return float(normalized)
  except ValueError:
    return None


def _replace_comparison_number(
  sentence: str,
  *,
  metric_family: str,
  replacement: str,
) -> str:
  output = str(sentence or "")
  if not output:
    return output

  number_pattern = re.compile(
    r"(?<![A-Za-z0-9_.-])-?\d(?:[\d.,]*\d)?%?(?![A-Za-z0-9_.-])"
  )
  matches = list(number_pattern.finditer(output))
  if not matches:
    return output

  for match in reversed(matches):
    token = match.group(0)
    numeric = _parse_localized_number_token(token)
    if numeric is None:
      continue
    family = str(metric_family or "").strip().lower()
    if family == "currency_vnd" and abs(numeric) < 1000:
      continue
    if family in {"ratio", "percentage"} and abs(numeric) > 1000:
      continue
    if family in {"count", "identifier", "text"}:
      continue
    return f"{output[:match.start()]}{replacement}{output[match.end():]}"

  return output


def _lint_comparison_claims(text: str, derived_facts: list[dict[str, Any]]) -> str:
  output = str(text or "")
  if not output:
    return output

  sentences = re.split(r"(?<=[.!?])\s+", output)
  corrected: list[str] = []
  for sentence in sentences:
    revised = sentence
    lowered_sentence = sentence.lower()
    for fact in derived_facts:
      if str(fact.get("fact_type", "")).strip().lower() not in {"pair_comparison", "period_delta"}:
        continue
      left_subject = str(fact.get("left_subject", "")).strip()
      right_subject = str(fact.get("right_subject", "")).strip()
      delta_display = str(fact.get("delta_display", "")).strip()
      if not left_subject or not right_subject or not delta_display:
        continue
      if left_subject.lower() not in lowered_sentence or right_subject.lower() not in lowered_sentence:
        continue
      if not COMPARISON_SIGNAL_PATTERN.search(sentence):
        continue
      raw_delta = _coerce_number(fact.get("delta_raw"))
      raw_delta_text = str(raw_delta) if raw_delta is not None else ""
      if delta_display in sentence or (raw_delta_text and raw_delta_text in sentence):
        continue
      revised = _replace_comparison_number(
        revised,
        metric_family=str(fact.get("metric_family", "")),
        replacement=delta_display,
      )
      break
    corrected.append(revised)
  return " ".join(part for part in corrected if part is not None).strip()


def _lint_insight_text_payload(
  payload: dict[str, Any],
  *,
  typed_facts: list[dict[str, Any]],
  derived_facts: list[dict[str, Any]],
) -> dict[str, Any]:
  if not isinstance(payload, dict):
    return payload

  fact_catalog = _build_fact_numeric_catalog(typed_facts, derived_facts)

  def _lint_text(value: str) -> str:
    return _lint_comparison_claims(_lint_numeric_fact_mentions(value, fact_catalog), derived_facts)

  if isinstance(payload.get("summary"), str):
    payload["summary"] = _lint_text(payload["summary"])

  for key in ("trends", "anomalies", "causes"):
    items = payload.get(key)
    if isinstance(items, list):
      payload[key] = [_lint_text(item) if isinstance(item, str) else item for item in items]

  actions = payload.get("actions")
  if isinstance(actions, list):
    for action in actions:
      if isinstance(action, dict) and isinstance(action.get("title"), str):
        action["title"] = _lint_text(action["title"])

  return payload


def _build_insight_user_payload(
  *,
  question: str,
  sql: str,
  rows: list[dict[str, Any]],
  tables: list[str],
  labels_map: dict[str, str],
  force_mode: str,
  computed_metrics: dict[str, Any],
  evidence_facts: list[str],
  typed_facts: list[dict[str, Any]],
  derived_facts: list[dict[str, Any]],
  persona: dict[str, Any] | None = None,
) -> dict[str, Any]:
  columns = list(rows[0].keys()) if rows else []
  payload: dict[str, Any] = {
    "question": question,
    "sql": sql,
    "field_labels": labels_map,
    "unit_metadata": _build_prompt_unit_metadata(rows, columns, labels_map),
    "typed_facts": typed_facts,
    "derived_facts": derived_facts,
    "result_sample": rows[: min(25, len(rows))],
    "computed_metrics": computed_metrics,
    "evidence_facts": evidence_facts,
    "tables": tables,
    "force_mode": force_mode,
  }
  if persona:
    payload["persona"] = persona

  # Inject org_memory glossary context (narrative-only, does NOT affect SQL)
  try:
    from org_memory_store import get_approved
    from request_context import get_current_org_id
    tenant = get_current_org_id("default")
    glossary_entries = get_approved(tenant_id=tenant, category="glossary")
    if glossary_entries:
      payload["org_glossary"] = [
        {"term": e["key"], "definition": e["value"]}
        for e in glossary_entries[:20]
        if e.get("value")
      ]
  except Exception:
    pass

  return payload


def _build_fallback_insight_prompt(
  *,
  question: str,
  sql: str,
  rows: list[dict[str, Any]],
  labels_map: dict[str, str],
  typed_facts: list[dict[str, Any]],
  derived_facts: list[dict[str, Any]],
) -> str:
  columns = list(rows[0].keys()) if rows else []
  unit_metadata = _build_prompt_unit_metadata(rows, columns, labels_map)
  return (
    f"CÂU HỎI: {question}\n\n"
    f"FIELD_LABELS: {json.dumps(labels_map, ensure_ascii=False)}\n\n"
    f"UNIT_METADATA: {json.dumps(unit_metadata, ensure_ascii=False)}\n\n"
    f"TYPED_FACTS: {json.dumps(typed_facts, ensure_ascii=False)}\n\n"
    f"DERIVED_FACTS: {json.dumps(derived_facts, ensure_ascii=False)}\n\n"
    f"SQL SỬ DỤNG: {sql}\n\n"
    f"KẾT QUẢ: {json.dumps(rows[:10], ensure_ascii=False)}"
  )


def _select_generation_mode(
  question: str,
  rows: list[dict[str, Any]],
  columns: list[str],
  *,
  kind: str,
) -> str:
  q = (question or "").strip().lower()
  is_complex_question = bool(COMPLEX_ANALYSIS_PATTERN.search(q))
  is_large_payload = len(rows) >= 30 or len(columns) >= 8

  if kind == "charts":
    # Chart recommendation is usually lightweight; only escalate on bigger/complex payloads.
    if is_large_payload:
      return "standard"
    return "saving"

  if is_complex_question or is_large_payload:
    return "standard"
  return "saving"


def _coerce_number(value: Any) -> float | None:
  if isinstance(value, bool):
    return None
  if isinstance(value, (int, float)):
    return float(value)
  return None


def _format_metric(value: float) -> str:
  return format_value_for_column("", value)


def _is_ratio_column(column: str) -> bool:
  lowered = str(column or "").strip().lower()
  return any(
    token in lowered
    for token in ("margin", "progress", "rate", "ratio", "share", "pct", "percent", "spi")
  )


def _format_value_for_column(column: str, value: Any) -> str:
  return format_value_for_column(column, value)


def _axis_family_for_metric(column: str) -> str:
  family = metric_family_for_column(column)
  return "percent" if family in {"ratio", "percentage"} else family


def _pick_dimension_column(columns: list[str], rows: list[dict[str, Any]], numeric_cols: list[str]) -> str:
  candidates: list[str] = []
  time_like = {
    "period",
    "date",
    "day",
    "month",
    "quarter",
    "year",
    "run_date",
    "order_date",
    "snapshot_date",
    "incident_date",
    "invoice_date",
  }
  for column in columns:
    if column in numeric_cols or column.endswith("_id"):
      continue
    if any(isinstance(row.get(column), str) and str(row.get(column)).strip() for row in rows):
      candidates.append(column)
  if not candidates:
    return columns[0] if columns else ""
  if len(candidates) == 1:
    return candidates[0]
  for column in candidates:
    if str(column).strip().lower() not in time_like:
      return column
  return candidates[0]


def _pick_target_id(row: dict[str, Any], dimension_column: str) -> str | None:
  preferred = ""
  if dimension_column.endswith("_name"):
    preferred = f"{dimension_column[:-5]}_id"
  elif dimension_column.endswith("_code"):
    preferred = f"{dimension_column[:-5]}_id"

  candidates = [preferred] if preferred else []
  candidates.extend(key for key in row.keys() if str(key).endswith("_id"))
  for key in candidates:
    if not key:
      continue
    value = row.get(key)
    if value is None:
      continue
    normalized = str(value).strip()
    if normalized:
      return normalized
  return None


def _metric_preferences_from_question(question: str | None) -> list[str]:
  normalized = str(question or "").lower()
  if re.search(r"(tỷ\s*lệ\s*lỗi|ty\s*le\s*loi|defect|phế\s*phẩm|phe\s*pham|scrap)", normalized, flags=re.IGNORECASE):
    return ["defect_rate_pct", "defect_rate", "defect_qty", "yield_rate", "actual_qty"]
  # Delivery-risk / downtime concern is checked BEFORE revenue so the insight
  # ranks the same driver the fusion headline does (mirrors
  # fusion._CONCERN_METRIC_HINTS ordering). A question like "...giảm rủi ro giao
  # hàng" that incidentally mentions "doanh thu SKU" must rank by downtime, not
  # revenue — otherwise the Nguyên nhân/Xu hướng block contradicts the SQL-
  # authority conclusion above it. If no downtime/OTD column exists, _pick_
  # primary_metric falls through to the revenue/preferred_order fallback.
  if re.search(
    r"(rủi\s*ro|rui\s*ro|giao\s*hàng|giao\s*hang|trễ\s*giao|tre\s*giao|đúng\s*hạn|dung\s*hạn|downtime|dừng\s*máy|dung\s*may)",
    normalized,
    flags=re.IGNORECASE,
  ):
    return ["downtime_hours", "duration_minutes", "downtime_minutes", "otd_pct", "late_order_count", "downtime_hours_by_reason"]
  if re.search(r"(doanh\s*thu|revenue|sales)", normalized, flags=re.IGNORECASE):
    return ["sales_revenue", "revenue", "revenue_net", "recognized_revenue", "booking_revenue", "room_revenue"]
  if re.search(r"(loi\s*nhuan|lợi\s*nhuận|bien\s*loi|biên\s*lợi|margin|profit)", normalized, flags=re.IGNORECASE):
    return ["gross_margin_pct", "margin_pct", "gross_profit", "profit", "margin", "gross_margin_by_sku"]
  if re.search(r"\boee\b|hieu\s*suat|hiệu\s*suất", normalized, flags=re.IGNORECASE):
    return ["oee", "availability", "performance", "quality_rate"]
  if re.search(r"(san\s*luong|sản\s*lượng|output|yield)", normalized, flags=re.IGNORECASE):
    return ["actual_qty", "output_qty", "production_yield", "yield_rate", "target_qty"]
  if re.search(r"(ton\s*kho|tồn\s*kho|inventory|vong\s*quay|vòng\s*quay)", normalized, flags=re.IGNORECASE):
    return ["inventory_turnover", "inventory_on_hand_days", "stock_qty", "inventory_qty"]
  if re.search(r"(don\s*hang|đơn\s*hàng|order)", normalized, flags=re.IGNORECASE):
    return ["order_count", "sales_revenue", "revenue"]
  return []


def _pick_primary_metric(
  numeric_cols: list[str],
  *,
  question: str | None = None,
  preferred_metric: str | None = None,
) -> str:
  if preferred_metric and preferred_metric in numeric_cols:
    return preferred_metric
  for key in _metric_preferences_from_question(question):
    if key in numeric_cols:
      return key
  preferred_order = [
    "sales_revenue",
    "profit",
    "revenue",
    "revenue_net",
    "gross_profit",
    "gross_margin_pct",
    "margin",
    "oee",
    "actual_qty",
    "output_qty",
    "production_yield",
    "yield_rate",
    "downtime_hours",
    "duration_minutes",
    "inventory_turnover",
    "inventory_on_hand_days",
    "billing_gap",
    "project_progress",
    "actual_progress_avg",
    "planned_progress",
    "progress_gap",
    "duration_gap_months",
    "contract_progress",
    "cost",
    "project_value",
    "metric_value",
  ]
  for key in preferred_order:
    if key in numeric_cols:
      return key
  return numeric_cols[0] if numeric_cols else ""


def _series_points(rows: list[dict[str, Any]], x_key: str, y_key: str) -> list[tuple[str, float]]:
  points: list[tuple[str, float]] = []
  for row in rows:
    y_value = _coerce_number(row.get(y_key))
    if y_value is None:
      continue
    x_value = row.get(x_key)
    points.append((str(x_value) if x_value is not None else "N/A", y_value))
  return points


def _build_chart_description(
  chart_type: str,
  x_key: str,
  y_keys: list[str],
  rows: list[dict[str, Any]],
  labels_map: dict[str, str],
) -> str:
  x_label = labels_map.get(x_key, field_label(x_key))
  y_labels = [labels_map.get(y_key, field_label(y_key)) for y_key in y_keys]

  # A metric label may already read "… theo <dim>" (e.g. "Số nhiệm vụ theo ban
  # chủ trì"); appending " theo <x_label>" then doubles it. Drop the suffix then.
  def _by(joined_y: str) -> str:
    return joined_y if f"theo {x_label}".lower() in joined_y.lower() else f"{joined_y} theo {x_label}"

  if not y_keys:
    return f"Biểu đồ thể hiện dữ liệu theo {x_label}."

  primary_key = y_keys[0]
  primary_label = y_labels[0] if y_labels else field_label(primary_key)
  primary_points = _series_points(rows, x_key, primary_key)
  if not primary_points:
    return f"Biểu đồ thể hiện {_by(', '.join(y_labels))}."

  primary_values = [value for _, value in primary_points]
  min_index = min(range(len(primary_values)), key=lambda idx: primary_values[idx])
  max_index = max(range(len(primary_values)), key=lambda idx: primary_values[idx])
  min_label, min_value = primary_points[min_index]
  max_label, max_value = primary_points[max_index]

  if chart_type == "pie":
    total = sum(primary_values)
    top_share = (max_value / total * 100) if total else 0
    return (
      f"Biểu đồ cơ cấu {primary_label} theo {x_label}: tổng đạt {_format_value_for_column(primary_key, total)}, "
      f"nhóm cao nhất là {max_label} với {_format_value_for_column(primary_key, max_value)} ({top_share:.1f}%)."
    )

  headline = _by(", ".join(y_labels))
  headline = headline[:1].upper() + headline[1:] if headline else headline
  primary_label_cap = primary_label[:1].upper() + primary_label[1:] if primary_label else primary_label

  # A categorical x-axis (a category, not a date) is a RANKING, not a trend —
  # "điểm đầu → điểm cuối tăng/giảm X%" reads as a time series and is meaningless
  # for a sorted list, whatever the chart type. Describe the spread instead.
  if not _x_is_time_axis(x_key, rows):
    if max_value == min_value:
      # Naming the same group as both the highest and the lowest is how a
      # ranking sentence reads when nothing differs — and when the value is 0,
      # the honest statement is that the thing has not happened yet.
      level = _format_value_for_column(primary_key, max_value)
      if max_value == 0:
        return f"Biểu đồ thể hiện {headline}. Chưa có {primary_label} ở bất kỳ {x_label} nào trong kỳ này."
      return (
        f"Biểu đồ thể hiện {headline}. "
        f"Toàn bộ {len(primary_points)} {x_label} đều ở mức {level} — không có chênh lệch để xếp hạng."
      )
    description = (
      f"Biểu đồ thể hiện {headline}. "
      f"{primary_label_cap} cao nhất ở {max_label} ({_format_value_for_column(primary_key, max_value)}) "
      f"và thấp nhất ở {min_label} ({_format_value_for_column(primary_key, min_value)})"
    )
    total = sum(primary_values)
    # Percentages do not add up to anything: "chiếm X% trên tổng 3,2" over a
    # column of rates is a number with no meaning.
    if metric_family_for_column(primary_key) == "ratio":
      total = 0
    # Only quote a share-of-total when the result isn't a truncated top-N list —
    # "chiếm X% trên tổng <partial sum>" is misleading when rows were LIMIT-capped.
    if total and len(rows) <= 12:
      top_share = (max_value / total * 100)
      description += f"; {max_label} chiếm {top_share:.1f}% trên tổng {_format_value_for_column(primary_key, total)}."
    else:
      description += "."
  else:
    first_label, first_value = primary_points[0]
    last_label, last_value = primary_points[-1]
    if first_value == 0:
      trend_phrase = "chưa đủ cơ sở tính % thay đổi"
    else:
      pct_change = ((last_value - first_value) / abs(first_value)) * 100
      if pct_change > 1:
        trend_phrase = f"tăng {pct_change:.1f}%"
      elif pct_change < -1:
        trend_phrase = f"giảm {abs(pct_change):.1f}%"
      else:
        trend_phrase = "gần như đi ngang"

    description = (
      f"Biểu đồ thể hiện {headline}. "
      f"{primary_label_cap} dao động từ {_format_value_for_column(primary_key, min_value)} ({min_label}) đến {_format_value_for_column(primary_key, max_value)} ({max_label}); "
      f"so với điểm đầu {first_label}, điểm cuối {last_label} {trend_phrase}."
    )

  if len(y_keys) >= 2:
    secondary_key = y_keys[1]
    secondary_label = y_labels[1] if len(y_labels) >= 2 else field_label(secondary_key)
    secondary_points = _series_points(rows, x_key, secondary_key)
    if secondary_points:
      secondary_values = [value for _, value in secondary_points]
      secondary_label = secondary_label[:1].upper() + secondary_label[1:]
      description += (
        f" {secondary_label} nằm trong khoảng "
        f"{_format_value_for_column(secondary_key, min(secondary_values))} - {_format_value_for_column(secondary_key, max(secondary_values))}."
      )

  return description


def _sanitize_chart(
  raw_chart: Any,
  *,
  columns: list[str],
  numeric_cols: list[str],
  rows: list[dict[str, Any]],
  labels_map: dict[str, str],
) -> ChartConfig | None:
  if not isinstance(raw_chart, dict):
    return None

  chart_type = str(raw_chart.get("type", "")).strip().lower()
  if chart_type not in ALLOWED_CHART_TYPES:
    return None

  x_key = str(raw_chart.get("x_key", "")).strip()
  if x_key not in columns:
    x_key = columns[0] if columns else ""
  if not x_key:
    return None

  # line/area draw a progression between neighbouring points. On a categorical
  # axis the neighbours are alphabetical or rank order, so the slope means
  # nothing — the model proposing "line theo ban chủ trì" gets a bar instead.
  if chart_type in {"line", "area"} and not _x_is_time_axis(x_key, rows):
    chart_type = "bar"

  y_keys_raw = raw_chart.get("y_keys", [])
  if not isinstance(y_keys_raw, list):
    y_keys_raw = []

  y_keys: list[str] = []
  for key in y_keys_raw:
    key_str = str(key).strip()
    if (
      key_str
      and key_str in columns
      and key_str != x_key
      and key_str in numeric_cols
      and key_str not in y_keys
    ):
      y_keys.append(key_str)

  y_keys = [key for key in y_keys if _has_declared_metric_unit(key)]

  if not y_keys:
    fallback = [col for col in numeric_cols if col != x_key]
    if fallback:
      y_keys = [fallback[0]]

  y_keys = [key for key in y_keys if _has_declared_metric_unit(key)]

  if chart_type == "pie":
    y_keys = y_keys[:1]
  else:
    y_keys = y_keys[:3]

  families_in_order: list[str] = []
  for key in y_keys:
    family = _axis_family_for_metric(key)
    if family not in families_in_order:
      families_in_order.append(family)

  if chart_type in {"bar", "line", "area"} and len(families_in_order) > 1:
    chart_type = "combo"
    combo_keys: list[str] = []
    seen_families: set[str] = set()
    for key in y_keys:
      family = metric_family_for_column(key)
      if family in seen_families:
        continue
      seen_families.add(family)
      combo_keys.append(key)
      if len(combo_keys) >= 2:
        break
    y_keys = combo_keys

  if chart_type == "combo":
    y_keys = y_keys[:2]

  if not y_keys:
    return None

  title = str(raw_chart.get("title", "")).strip() or f"Biểu đồ {labels_map.get(x_key, field_label(x_key))}"
  fallback_description = str(raw_chart.get("description", "")).strip()
  description = _build_chart_description(chart_type, x_key, y_keys, rows, labels_map)
  if not description:
    description = (
      _replace_technical_field_names(fallback_description, labels_map)
      or "Biểu đồ được đề xuất tự động từ kết quả truy vấn."
    )

  # Final guardrail: never leak raw technical field names in human-facing chart text.
  title = _replace_technical_field_names(title, labels_map)
  description = _replace_technical_field_names(description, labels_map)

  colors_raw = raw_chart.get("colors", [])
  colors = [str(c).strip() for c in colors_raw if str(c).strip()] if isinstance(colors_raw, list) else []
  if not colors:
    colors = DEFAULT_CHART_COLORS

  takeaway, highlight, reference = _chart_story_fields(
    x_key=x_key,
    y_keys=y_keys,
    rows=rows,
    labels_map=labels_map,
  )

  return ChartConfig(
    type=chart_type,
    x_key=x_key,
    y_keys=y_keys,
    title=title,
    description=description,
    colors=colors,
    takeaway=takeaway,
    highlight=highlight,
    reference=reference,
  )


# Time-axis x columns must render as line/area (and thus become brushable) — a
# time trend plotted as bars defeats the C2 brush interaction. The deterministic
# trend builders all alias the bucket column `period`, so a name check alone (the
# original date/month/ngay tokens) missed every trend chart. The value-shape
# fallback (YYYY-MM / YYYY-MM-DD / YYYY-Qn / YYYY-Www) also catches LLM-aliased
# time columns. The dash form is required so 4-digit product codes aren't flagged.
_TIME_NAME_TOKENS = ("date", "month", "thang", "ngay", "year", "period")
_TIME_VALUE_RE = re.compile(r"^(19|20)\d{2}-(\d{2}|Q[1-4]|W\d{1,2})(-\d{2})?$", re.IGNORECASE)


def _x_is_time_axis(x_key: str, rows: list[dict]) -> bool:
  name = str(x_key or "").lower()
  if any(token in name for token in _TIME_NAME_TOKENS):
    return True
  values = [str(r.get(x_key, "")).strip() for r in rows[:8]]
  values = [v for v in values if v]
  return len(values) >= 2 and all(_TIME_VALUE_RE.match(v) for v in values)


def _chart_story_fields(
  *,
  x_key: str,
  y_keys: list[str],
  rows: list[dict[str, Any]],
  labels_map: dict[str, str],
) -> tuple[str | None, list[str], dict[str, Any] | None]:
  if not y_keys:
    return None, [], None
  primary_key = y_keys[0]
  return build_story(
    rows,
    x_key=x_key,
    y_key=primary_key,
    group_count=len({str(row.get(x_key)) for row in rows if row.get(x_key) is not None}),
    dim_label=labels_map.get(x_key, field_label(x_key)),
    metric_label=labels_map.get(primary_key, field_label(primary_key)),
    is_ratio=metric_family_for_column(primary_key) in ("ratio", "percentage"),
    is_time_axis=_x_is_time_axis(x_key, rows),
  )


def _fallback_chart_configs(
  question: str,
  rows: list[dict],
  columns: list[str],
  labels_map: dict[str, str],
) -> list[ChartConfig]:
  if not rows or not columns:
    return []

  # A single data row has no meaningful x-axis — a one-bar / "X to X" chart with
  # an N/A axis just looks broken (scalars, "…nào nhiều nhất" LIMIT 1, filtered
  # counts). Applies whatever columns[0] happens to be (incl. a NULL column).
  if len(rows) <= 1:
    return []

  numeric_cols = [
    col
    for col in _numeric_columns(rows, columns)
    if _has_declared_metric_unit(col)
  ]
  if not numeric_cols:
    return []

  primary_metric = _pick_primary_metric(numeric_cols, question=question)
  if primary_metric in numeric_cols:
    numeric_cols = [primary_metric, *[col for col in numeric_cols if col != primary_metric]]

  x_key = _pick_dimension_column(columns, rows, numeric_cols)
  is_time_axis = _x_is_time_axis(x_key, rows)

  charts: list[ChartConfig] = []

  primary_type = "line" if is_time_axis else "bar"
  _metric_label = str(labels_map.get(numeric_cols[0]) or "").strip()
  _dim_label = str(labels_map.get(x_key) or "").strip()
  if _metric_label and _dim_label and _dim_label.lower() not in _metric_label.lower():
    _primary_title = f"{_metric_label} theo {_dim_label}"
  elif _metric_label:
    _primary_title = _metric_label
  else:
    _primary_title = "Xu hướng chỉ số chính"
  _primary_title = _primary_title[:1].upper() + _primary_title[1:] if _primary_title else _primary_title
  primary_story = _chart_story_fields(
    x_key=x_key, y_keys=[numeric_cols[0]], rows=rows, labels_map=labels_map
  )
  charts.append(
    ChartConfig(
      type=primary_type,
      x_key=x_key,
      y_keys=[numeric_cols[0]],
      title=_primary_title,
      description=_build_chart_description(primary_type, x_key, [numeric_cols[0]], rows, labels_map),
      colors=DEFAULT_CHART_COLORS,
      takeaway=primary_story[0],
      highlight=primary_story[1],
      reference=primary_story[2],
    )
  )

  # Only combine SAME-unit-family metrics on one axis. Pairing sales_revenue
  # (currency) with order_count (count) renders the count series at a tiny scale
  # and misreads "top khách hàng theo doanh thu" as an order-count chart (prod
  # blocker). A different-family secondary is dropped rather than co-plotted.
  _primary_family = metric_family_for_column(numeric_cols[0])
  _combo_keys = [numeric_cols[0]] + [
    col for col in numeric_cols[1:3] if metric_family_for_column(col) == _primary_family
  ]
  if len(_combo_keys) >= 2:
    second_type = "combo" if is_time_axis else "bar"
    combo_story = _chart_story_fields(
      x_key=x_key, y_keys=_combo_keys, rows=rows, labels_map=labels_map
    )
    charts.append(
      ChartConfig(
        type=second_type,
        x_key=x_key,
        y_keys=_combo_keys,
        title="So sánh các chỉ số chính",
        description=_build_chart_description(second_type, x_key, _combo_keys, rows, labels_map),
        colors=DEFAULT_CHART_COLORS,
        takeaway=combo_story[0],
        highlight=combo_story[1],
        reference=combo_story[2],
      )
    )

  # A pie divides ONE total into parts. A column of rates has no total — the
  # "tổng đạt 88,19%" it printed was three percentages added together.
  if len(rows) <= 8 and metric_family_for_column(numeric_cols[0]) != "ratio":
    pie_story = _chart_story_fields(
      x_key=x_key, y_keys=[numeric_cols[0]], rows=rows, labels_map=labels_map
    )
    charts.append(
      ChartConfig(
        type="pie",
        x_key=x_key,
        y_keys=[numeric_cols[0]],
        title="Cơ cấu theo nhóm",
        description=_build_chart_description("pie", x_key, [numeric_cols[0]], rows, labels_map),
        colors=DEFAULT_CHART_COLORS,
        takeaway=pie_story[0],
        highlight=pie_story[1],
        reference=pie_story[2],
      )
    )

  q_lower = question.lower()
  # "Diễn tiến tích lũy" over ban chủ trì accumulates nothing — the question
  # word "tiến độ" is not enough, the axis has to be ordered in time.
  if "tiến độ" in q_lower and is_time_axis and len(numeric_cols) >= 1:
    area_story = _chart_story_fields(
      x_key=x_key, y_keys=[numeric_cols[0]], rows=rows, labels_map=labels_map
    )
    charts.append(
      ChartConfig(
        type="area",
        x_key=x_key,
        y_keys=[numeric_cols[0]],
        title="Diễn tiến tích lũy",
        description=_build_chart_description("area", x_key, [numeric_cols[0]], rows, labels_map),
        colors=DEFAULT_CHART_COLORS,
        takeaway=area_story[0],
        highlight=area_story[1],
        reference=area_story[2],
      )
    )

  return charts[:4]


def _apply_drillable(charts: list[ChartConfig]) -> list[ChartConfig]:
  """C2: mark charts interactive so a click (categorical) or range-brush
  (time-series) triggers a guarded finer-grain pipeline query. Gated by
  CHART_DRILL_ENABLED — flag-off is a pure no-op, so charts behave exactly as
  before until the feature is on."""
  if not settings.CHART_DRILL_ENABLED:
    return charts
  for chart in charts:
    ctype = getattr(chart, "type", None)
    if not getattr(chart, "x_key", None):
      continue
    if ctype in ("bar", "pie"):
      chart.drillable = True
    elif ctype in ("line", "area"):
      # Time-series: a brush range re-queries that window (a point-click drill
      # doesn't apply to a continuous axis). drill_dim names the time dimension.
      chart.brushable = True
    else:
      continue
    if not getattr(chart, "drill_dim", None):
      chart.drill_dim = chart.x_key
  return charts


async def generate_chart_configs(
  question: str,
  sql: str,
  rows: list[dict],
  columns: list[str],
  tables: list[str],
) -> list[ChartConfig]:
  if not rows or not columns:
    return []

  # A single data row has no meaningful x-axis — a one-bar / "X to X" chart with
  # an N/A axis just looks broken. Scalars and "…nào nhiều nhất" (LIMIT 1) land here.
  if len(rows) <= 1:
    return []

  numeric_cols = _numeric_columns(rows, columns)
  if not numeric_cols:
    return []
  labels_map = field_labels(columns)

  force_mode = _select_generation_mode(question, rows, columns, kind="charts")
  cache_key = _build_generation_cache_key(
    namespace="charts",
    question=question,
    sql=sql,
    rows=rows,
    columns=columns,
    tables=tables,
    force_mode=force_mode,
    prompt_version=CHART_PROMPT_VERSION,
  )
  cached = get_named_cache("charts", cache_key)
  if isinstance(cached, list):
    try:
      return _apply_drillable([ChartConfig(**item) if isinstance(item, dict) else item for item in cached][:4])
    except Exception:
      pass

  prompt_payload = {
    "question": question,
    "sql": sql,
    "columns": columns,
    "field_labels": labels_map,
    "numeric_columns": numeric_cols,
    "tables": tables,
    "sample_rows": rows[: min(100, len(rows))],
    "force_mode": force_mode,
  }
  user_prompt = (
    json.dumps(prompt_payload, ensure_ascii=False)
  )

  raw: Any
  try:
    selected = await generate_structured_output(
      kind="charts",
      system_prompt=CHART_SYSTEM_PROMPT,
      user_prompt=user_prompt,
      model_type=ChartSelection,
      temperature=0.1,
      schema_name="chart_selection",
      force_mode=force_mode,
    )
    raw = selected.model_dump()
  except Exception:
    fallback_force_mode = force_mode if settings.production_upgrades_enabled or settings.ENABLE_INSIGHT_FALLBACK_FORCE_MODE else None
    raw = await llm_generate_insight(CHART_SYSTEM_PROMPT, user_prompt, force_mode=fallback_force_mode)

  candidates: list[Any] = []
  if isinstance(raw, dict):
    if isinstance(raw.get("charts"), list):
      candidates = raw["charts"]
    elif isinstance(raw.get("visualizations"), list):
      candidates = raw["visualizations"]
  elif isinstance(raw, list):
    candidates = raw

  charts: list[ChartConfig] = []
  for candidate in candidates[:8]:
    chart = _sanitize_chart(
      candidate,
      columns=columns,
      numeric_cols=numeric_cols,
      rows=rows,
      labels_map=labels_map,
    )
    if chart:
      charts.append(chart)
    if len(charts) >= 4:
      break

  if charts:
    set_named_cache(
      "charts",
      cache_key,
      [chart.model_dump() for chart in charts],
      ttl=max(300, int(settings.CACHE_TTL_SECONDS // 2)),
    )
    return _apply_drillable(charts)

  fallback = _fallback_chart_configs(question, rows, columns, labels_map)
  if fallback:
    set_named_cache(
      "charts",
      cache_key,
      [chart.model_dump() for chart in fallback],
      ttl=max(300, int(settings.CACHE_TTL_SECONDS // 2)),
    )
  return _apply_drillable(fallback)


def _strategy_from_context() -> str | None:
  """Best-effort planning strategy for confidence scoring.

  Insight generation only sees data-shape features; the pipeline patches the
  strategy-aware confidence afterward (see _query_pipeline). Returning None
  here keeps insight.py decoupled from the planner ContextVar.
  """
  return None


def build_deterministic_insight_payload(
  question: str,
  rows: list[dict[str, Any]],
  columns: list[str],
  tables: list[str],
) -> InsightResponse:
  labels_map = field_labels(columns)
  if not rows or not columns:
    return InsightResponse(
      summary="Truy vấn đã chạy thành công nhưng không có dữ liệu để phân tích.",
      trends=[],
      anomalies=[],
      causes=[],
      actions=[
        ActionItem(
          title="Rà soát lại bộ lọc thời gian hoặc điều kiện truy vấn để bổ sung dữ liệu.",
          type="report",
          priority="low",
        )
      ],
      confidence=compute_confidence({"has_data": False, "row_count": 0}).score,
      data_sources=tables,
    )

  numeric_cols = _numeric_columns(rows, columns)
  if not numeric_cols:
    return InsightResponse(
      summary=f"Đã liệt kê {len(rows)} bản ghi khớp với yêu cầu. Xem bảng chi tiết bên dưới.",
      trends=[],
      anomalies=[],
      causes=[],
      actions=[],
      confidence=compute_confidence(
        {"has_data": True, "has_numeric_cols": False, "row_count": len(rows)}
      ).score,
      data_sources=tables,
    )

  dimension_column = _pick_dimension_column(columns, rows, numeric_cols)
  metric_column = _pick_primary_metric(numeric_cols, question=question)

  # Single-row aggregate (e.g. "Tổng doanh thu hiện tại") has NO leading entity —
  # phrasing it as "X đang dẫn đầu" treats the metric value as an entity, and the
  # entity ranking/trend/action machinery is meaningless. Summarize as a total.
  _dim_is_real = bool(dimension_column) and dimension_column not in numeric_cols
  if len(rows) == 1 and not _dim_is_real:
    only = rows[0]
    metric_bits: list[str] = []
    for col in numeric_cols[:3]:
      val = _coerce_number(only.get(col))
      if val is None:
        continue
      lbl = labels_map.get(col, field_label(col))
      metric_bits.append(f"{lbl.lower()} {_format_value_for_column(col, val)}")
    headline_label = labels_map.get(metric_column, field_label(metric_column))
    headline_label = (headline_label[:1].upper() + headline_label[1:]) if headline_label else headline_label
    headline_val = _coerce_number(only.get(metric_column))
    if headline_val is not None:
      summary = f"{headline_label} hiện tại là {_format_value_for_column(metric_column, headline_val)}."
    else:
      summary = f"Tổng hợp hiện tại: {', '.join(metric_bits)}." if metric_bits else "Đã tính kết quả tổng hợp."
    trends = [f"Chi tiết: {'; '.join(metric_bits)}."] if len(metric_bits) >= 2 else []
    return InsightResponse(
      summary=summary,
      trends=trends,
      anomalies=[],
      causes=[],
      actions=[],
      confidence=compute_confidence({"has_data": True, "row_count": 1}).score,
      data_sources=tables,
    )

  metric_values = [(_coerce_number(row.get(metric_column)), row) for row in rows]
  metric_values = [(value, row) for value, row in metric_values if value is not None]
  metric_label = labels_map.get(metric_column, field_label(metric_column))
  dimension_label = labels_map.get(dimension_column, field_label(dimension_column))

  if metric_values:
    top_value, top_row = max(metric_values, key=lambda item: item[0])
    low_value, low_row = min(metric_values, key=lambda item: item[0])
    avg_value = sum(value for value, _ in metric_values) / len(metric_values)
  else:
    top_value, top_row, low_value, low_row, avg_value = 0.0, rows[0], 0.0, rows[-1], 0.0

  top_name = str(top_row.get(dimension_column, "Nhóm dẫn đầu")).strip() or "Nhóm dẫn đầu"
  low_name = str(low_row.get(dimension_column, "Nhóm cuối")).strip() or "Nhóm cuối"

  # "X nào ÍT nhất/thấp nhất" asks about the MINIMUM — the headline sentence must
  # frame around the low value, not always the max ("đang dẫn đầu"). Without this,
  # a SQL correctly sorted ASC still narrates "<the group with the MOST> đang dẫn
  # đầu" (QA: "Đơn vị nào có ít nhiệm vụ nhất?" answered with the department that
  # has the MOST tasks). Shared across templates — is_ascending_rank_question
  # already exists for exactly this ("thấp nhất/ít nhất/nhỏ nhất/lowest/min").
  try:
    from planner_intent import is_ascending_rank_question
    _ascending = is_ascending_rank_question(question)
  except Exception:
    _ascending = False
  if _ascending:
    summary_parts = [
      f"Kết quả hiện cho thấy {low_name} có {metric_label.lower()} thấp nhất, ở mức {_format_value_for_column(metric_column, low_value)}."
    ]
  else:
    summary_parts = [
      f"Kết quả hiện cho thấy {top_name} đang dẫn đầu về {metric_label.lower()} với {_format_value_for_column(metric_column, top_value)}."
    ]
  if len(metric_values) >= 2 and top_value != low_value:
    # The distance between two rates is measured in percentage POINTS. Writing
    # "khoảng cách … là 100,00%" reads as a hundredfold difference.
    gap = _format_value_for_column(metric_column, top_value - low_value)
    if metric_family_for_column(metric_column) == "ratio":
      gap = f"{gap.rstrip('%').strip()} điểm %"
    summary_parts.append(
      f"Khoảng cách giữa vị trí đầu và cuối trong nhóm top {len(rows)} là {gap}."
    )

  trends: list[str] = []
  anomalies: list[str] = []
  causes: list[str] = []
  actions: list[ActionItem] = []

  if "margin" in numeric_cols:
    margin_values = [_coerce_number(row.get("margin")) for row in rows]
    margin_values = [value for value in margin_values if value is not None]
    if margin_values:
      avg_margin = sum(margin_values) / len(margin_values)
      top_margin_row = max(rows, key=lambda row: _coerce_number(row.get("margin")) or float("-inf"))
      low_margin_row = min(rows, key=lambda row: _coerce_number(row.get("margin")) or float("inf"))
      summary_parts.append(f"Biên lợi nhuận trung bình của nhóm top đạt {avg_margin * 100:.1f}%.")
      trends.append(
        f"Biên lợi nhuận dao động từ {_format_value_for_column('margin', low_margin_row.get('margin'))} đến {_format_value_for_column('margin', top_margin_row.get('margin'))}."
      )
      causes.append(
        f"Chênh lệch biên lợi nhuận giữa {str(top_margin_row.get(dimension_column, '')).strip() or 'nhóm dẫn đầu'} và {low_name} cho thấy cấu trúc doanh thu/chi phí không đồng đều."
      )
      low_margin_value = _coerce_number(low_margin_row.get("margin"))
      if low_margin_value is not None and low_margin_value < avg_margin - 0.03:
        anomalies.append(
          f"{low_name} có biên lợi nhuận thấp nhất, chỉ đạt {_format_value_for_column('margin', low_margin_value)}."
        )
        actions.append(
          ActionItem(
            title=f"Rà soát chi phí và cơ cấu lợi nhuận của {low_name}.",
            type="task",
            priority="medium",
            target_id=_pick_target_id(low_margin_row, dimension_column),
          )
        )

  if "progress_gap" in numeric_cols:
    delayed_rows: list[tuple[float, dict[str, Any]]] = []
    ahead_rows: list[tuple[float, dict[str, Any]]] = []
    for row in rows:
      gap = _coerce_number(row.get("progress_gap"))
      if gap is None:
        continue
      if gap > 0.03:
        delayed_rows.append((gap, row))
      elif gap < -0.03:
        ahead_rows.append((gap, row))

    if delayed_rows:
      worst_gap, worst_row = max(delayed_rows, key=lambda item: item[0])
      worst_name = str(worst_row.get(dimension_column, "")).strip() or "một dự án"
      trends.append(
        f"Có {len(delayed_rows)}/{len(rows)} {dimension_label.lower()} đang chưa theo kịp kế hoạch; {worst_name} lệch {_format_value_for_column('progress_gap', worst_gap)}."
      )
      anomalies.append(
        f"{worst_name} có độ lệch kế hoạch lớn nhất: {_format_value_for_column('progress_gap', worst_gap)}."
      )
      causes.append(
        "Lợi nhuận cao chưa đồng nghĩa với bám sát kế hoạch; một số hơp phần đang ghi nhận tại chính tốt hơn tiến độ triển khai."
      )
      actions.append(
        ActionItem(
          title=f"Ưu tiên kiểm tra tiến độ và mốc kế hoạch của {worst_name}.",
          type="alert",
          priority="high",
          target_id=_pick_target_id(worst_row, dimension_column),
        )
      )
    elif ahead_rows:
      best_gap, best_row = min(ahead_rows, key=lambda item: item[0])
      best_name = str(best_row.get(dimension_column, "")).strip() or "một dự án"
      trends.append(
        f"{best_name} đang về trước kế hoạch {_format_value_for_column('progress_gap', abs(best_gap))}."
      )

  # A share-of-total needs a total that means something. Summing a column of
  # rates gives "chiếm 11,3% tổng tỷ lệ đã báo cáo kết quả" — a number built from
  # adding percentages together, which is not a quantity at all.
  if metric_values and metric_family_for_column(metric_column) != "ratio":
    total_metric = sum(value for value, _ in metric_values)
    concentration = (top_value / total_metric * 100.0) if total_metric else 0.0
    share_text = f"{concentration:.1f}".replace(".", ",")
    measure = metric_label.lower()
    measure = measure[len("tổng "):] if measure.startswith("tổng ") else measure
    trends.append(f"{top_name} chiếm {share_text}% tổng {measure} của nhóm top.")
    if concentration >= 30:
      causes.append(f"Kết quả đang tập trung nhiều vào {top_name}, cho thấy cơ cấu phân bổ chưa đồng đều.")
      actions.append(
        ActionItem(
          title=f"Lập báo cáo so sánh sâu giữa {top_name} và các {dimension_label.lower()} còn lại.",
          type="report",
          priority="medium" if concentration >= 40 else "low",
          target_id=_pick_target_id(top_row, dimension_column),
        )
      )

  if not trends:
    trends.append(
      f"Nhóm kết quả đang được sắp xếp theo {metric_label.lower()} và duy trì mức trung bình {_format_value_for_column(metric_column, avg_value)}."
    )
  if not causes:
    causes.append(
      _default_deterministic_cause(
        template=get_current_org_template(),
        metric_column=metric_column,
        metric_label=metric_label,
        dimension_label=dimension_label,
      )
    )
  if not actions:
    actions.append(
      ActionItem(
        title=f"Theo dõi định kỳ nhóm top {len(rows)} {dimension_label.lower()} theo {metric_label.lower()} để phản ứng sớm khi xu hướng đảo chiều.",
        type="report",
        priority="low",
        target_id=_pick_target_id(top_row, dimension_column),
      )
    )

  summary = re.sub(r"\s+", " ", " ".join(part.strip() for part in summary_parts if part and part.strip())).strip()

  return InsightResponse(
    summary=_replace_technical_field_names(summary, labels_map),
    trends=[_replace_technical_field_names(item, labels_map) for item in trends[:3] if str(item).strip()],
    anomalies=[_replace_technical_field_names(item, labels_map) for item in anomalies[:3] if str(item).strip()],
    causes=[_replace_technical_field_names(item, labels_map) for item in causes[:3] if str(item).strip()],
    actions=actions[:3],
    confidence=compute_confidence(
      {
        "has_data": True,
        "has_numeric_cols": True,
        "row_count": len(rows),
        "strategy": _strategy_from_context(),
      }
    ).score,
    data_sources=tables,
  )


def _default_deterministic_cause(
  *,
  template: str,
  metric_column: str,
  metric_label: str,
  dimension_label: str,
) -> str:
  if metric_family_for_column(metric_column) != "currency_vnd":
    if template == "pmo_task_tracking":
      return (
        f"Chênh lệch {metric_label.lower()} giữa các {dimension_label.lower()} phản ánh "
        "phạm vi công việc được giao và mức độ tham gia các đầu việc trọng tâm khác nhau."
      )
    return (
      f"Chênh lệch {metric_label.lower()} giữa các {dimension_label.lower()} "
      "phản ánh mức độ hoạt động và hiệu suất vận hành khác nhau."
    )

  if template == "mechanical_manufacturing":
    return (
      f"Khác biệt giữa các {dimension_label.lower()} chủ yếu đến từ mix sản phẩm, "
      "giá bán, sản lượng và hiệu suất vận hành không đồng đều."
    )
  if template == "commerce_logistics":
    return (
      f"Khác biệt giữa các {dimension_label.lower()} chủ yếu đến từ mix sản phẩm, "
      "chính sách giá và kênh bán hàng không đồng đều."
    )
  if template == "real_estate_services":
    return (
      f"Khác biệt giữa các {dimension_label.lower()} chủ yếu đến từ cơ cấu sản phẩm, "
      "mức giá và tốc độ chốt giao dịch không đồng đều."
    )
  return (
    f"Khác biệt hiệu quả giữa các {dimension_label.lower()} đến từ quy mô doanh thu "
    "và biên lợi nhuận không đồng đều."
  )


def _resolve_persona_hint_for_request() -> dict[str, Any] | None:
    try:
      from personas import get_current_persona_hint
      from metric_registry import get_current_org_template
      return get_current_persona_hint(get_current_org_template())
    except Exception:
      return None


def _skill_insight_context_for_request() -> str:
  try:
    import yaml

    template = get_current_org_template()
    skills_dir = Path(__file__).resolve().parents[1] / "skills"
    parts: list[str] = []
    for skill_dir in sorted(skills_dir.iterdir()) if skills_dir.exists() else []:
      manifest_path = skill_dir / "manifest.yml"
      prompt_path = skill_dir / "prompts" / "insight.md"
      if not manifest_path.exists() or not prompt_path.exists():
        continue
      manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
      if template not in (manifest.get("templates") or []):
        continue
      display_name = str(manifest.get("display_name") or skill_dir.name).strip()
      parts.append(f"# Skill: {display_name}\n{prompt_path.read_text(encoding='utf-8')}")
    return "\n\n".join(parts).strip()
  except Exception:
    return ""


def _build_deterministic_summary(
    question: str,
    rows: list[dict[str, Any]],
    columns: list[str],
    tables: list[str],
) -> str:
    """W3b: Build a lightweight deterministic summary string for streaming.

    Returns a short Vietnamese summary sentence based on the query result shape.
    Used to stream word-by-word via insight_summary_delta SSE events while the
    full LLM insight resolves in the background. No LLM call — instant.
    """
    if not rows or not columns:
        return "Truy vấn đã chạy thành công nhưng không có dữ liệu để phân tích."

    n = len(rows)
    numeric_cols = _numeric_columns(rows, columns)
    if not numeric_cols:
        return f"Đã tìm thấy {n} kết quả. Đang phân tích chi tiết..."

    metric_col = _pick_primary_metric(numeric_cols, question=question)
    metric_label = field_label(metric_col)
    values = [_coerce_number(r.get(metric_col)) for r in rows if _coerce_number(r.get(metric_col)) is not None]
    if not values:
        return f"Đã tìm thấy {n} kết quả. Đang phân tích chi tiết..."

    total = sum(values)
    top_val = max(values)
    dim_col = _pick_dimension_column(columns, rows, numeric_cols)
    dim_label = field_label(dim_col) if dim_col else ""

    if dim_col and n > 1:
        top_row = max(rows, key=lambda r: _coerce_number(r.get(metric_col)) or 0.0)
        top_name = str(top_row.get(dim_col) or "")
        try:
            from units import format_value_for_column
            top_display = format_value_for_column(metric_col, top_val)
        except Exception:
            top_display = f"{top_val:,.0f}"
        return (
            f"Đã phân tích {n} {dim_label or 'mục'}. "
            f"{dim_label.capitalize() or 'Mục'} dẫn đầu: {top_name} với {metric_label} {top_display}. "
            "Đang tổng hợp phân tích chi tiết..."
        )

    try:
        from units import format_value_for_column
        total_display = format_value_for_column(metric_col, total)
    except Exception:
        total_display = f"{total:,.0f}"
    return f"Tổng {metric_label}: {total_display} từ {n} kết quả. Đang tổng hợp phân tích chi tiết..."


def _insight_system_prompt_for_request() -> tuple[str, str]:
  skill_context = _skill_insight_context_for_request()
  if not skill_context:
    return f"{INSIGHT_SYSTEM_PROMPT}\n{INSIGHT_EVIDENCE_APPEND}", INSIGHT_PROMPT_VERSION
  return (
    f"{INSIGHT_SYSTEM_PROMPT}\n\n{skill_context}\n{INSIGHT_EVIDENCE_APPEND}",
    f"{INSIGHT_PROMPT_VERSION}:skill:{get_current_org_template()}",
  )


def _compute_dimension_metrics(rows: list[dict[str, Any]], columns: list[str]) -> dict[str, Any]:
  """Total/top-item/share across the first numeric column x the first string
  dimension column. Extracted from generate_insight_payload (behavior-preserving)
  so collect_insight_digit_allowlist can feed the same computed facts into the
  digit-gate allowlist without duplicating this logic (Fix 1, chat-trust batch)."""
  computed_metrics: dict[str, Any] = {}
  if rows and columns:
    numeric_cols = _numeric_columns(rows, columns)
    first_numeric = numeric_cols[0] if numeric_cols else ""
    candidate_dim = next(
      (
        col
        for col in columns
        if col != first_numeric and any(isinstance(row.get(col), str) for row in rows)
      ),
      "",
    )

    if first_numeric and candidate_dim:
      value_points: list[tuple[str, float]] = []
      for row in rows:
        value = _coerce_number(row.get(first_numeric))
        dim_value = row.get(candidate_dim)
        if value is None or dim_value is None:
          continue
        value_points.append((str(dim_value), float(value)))

      if value_points:
        total_value = sum(item[1] for item in value_points)
        top_item = max(value_points, key=lambda item: item[1])
        share_percent = (top_item[1] / total_value * 100.0) if total_value else 0.0
        computed_metrics = {
          "primary_dimension": candidate_dim,
          "primary_metric": first_numeric,
          "total_metric_value": round(total_value, 2),
          "top_item_name": top_item[0],
          "top_item_value": round(top_item[1], 2),
          "top_item_share_percent": round(share_percent, 2),
        }
  return computed_metrics


def collect_insight_digit_allowlist(
  question: str,
  rows: list[dict[str, Any]],
  columns: list[str],
) -> list[str]:
  """Digit-gate allowlist for the insight narrative (Fix 1, chat-trust batch).

  Mirrors exactly what generate_insight_payload feeds the LLM — every raw row
  cell, the question text, and the typed/derived/computed facts — so a legit
  narrative that states a SUM/delta/share *computed from* the rows (not
  literally present in any single cell) is never mistaken for a fabrication.
  Pure / side-effect-free; safe for the pipeline gate to call unconditionally.
  """
  labels_map = field_labels(columns)
  computed_metrics = _compute_dimension_metrics(rows, columns)
  evidence_facts = _build_evidence_facts(question, rows, columns)
  typed_facts = _build_typed_facts(rows, columns, labels_map)
  derived_facts = _build_derived_facts(question, rows, columns, labels_map, computed_metrics)

  parts: list[str] = []

  def _add_number(value: Any) -> None:
    part = number_gate.digits_from_number(value)
    if part:
      parts.append(part)

  def _add_text(value: Any) -> None:
    for match in number_gate.DIGIT_RUN.finditer(str(value or "")):
      part = number_gate.digits(match.group())
      if part:
        parts.append(part)

  _add_text(question)

  for row in rows:
    for value in row.values():
      if isinstance(value, bool):
        continue
      if isinstance(value, (int, float)):
        _add_number(value)
      else:
        _add_text(value)

  for fact in typed_facts:
    _add_number(fact.get("raw_value"))
    _add_text(fact.get("display_value"))

  for fact in derived_facts:
    for key in ("delta_raw", "delta_pct_raw", "max_value_raw", "min_value_raw", "raw_value"):
      if key in fact:
        _add_number(fact.get(key))
    for key in ("delta_display", "delta_pct_display", "max_value_display", "min_value_display", "display_value"):
      if key in fact:
        _add_text(fact.get(key))

  for value in computed_metrics.values():
    if isinstance(value, (int, float)) and not isinstance(value, bool):
      _add_number(value)
    else:
      _add_text(value)

  for text in evidence_facts:
    _add_text(text)

  return [p for p in parts if p]


async def generate_insight_payload(question: str, sql: str, rows: list[dict], tables: list[str]) -> InsightResponse:
    columns = list(rows[0].keys()) if rows else []
    # Empty result set: skip the LLM entirely. Feeding it a payload of empty
    # typed_facts/derived_facts/evidence_facts/result_sample makes the model
    # parrot those internal key names back into the summary ("... typed_facts/
    # derived_facts/evidence_facts/result_sample rỗng ..."). A 0-row answer only
    # needs a plain "nothing matched" line. (Same class as the deterministic
    # empty-row strings already used elsewhere in this module.)
    if not rows or not columns:
      return InsightResponse(
        summary=(
          "Truy vấn đã chạy thành công nhưng không có bản ghi nào khớp với tiêu chí trong câu hỏi. "
          "Có thể kỳ báo cáo hiện tại chưa phát sinh dữ liệu cho điều kiện này, hoặc cần điều chỉnh lại bộ lọc."
        ),
        trends=[],
        anomalies=[],
        causes=[],
        actions=[],
        confidence=0.0,
        data_sources=tables,
      )
    labels_map = field_labels(columns)
    force_mode = _select_generation_mode(question, rows, columns, kind="insight")
    persona_hint = _resolve_persona_hint_for_request()
    insight_system_prompt, insight_prompt_version = _insight_system_prompt_for_request()
    cache_key = _build_generation_cache_key(
      namespace="insight",
      question=question,
      sql=sql,
      rows=rows,
      columns=columns,
      tables=tables,
      force_mode=force_mode,
      prompt_version=insight_prompt_version,
      persona_id=str((persona_hint or {}).get("id") or ""),
      persona_version=str((persona_hint or {}).get("definition_version") or ""),
    )
    computed_metrics = _compute_dimension_metrics(rows, columns)
    evidence_facts = _build_evidence_facts(question, rows, columns)
    typed_facts = _build_typed_facts(rows, columns, labels_map)
    derived_facts = _build_derived_facts(question, rows, columns, labels_map, computed_metrics)

    cached = get_named_cache("insight", cache_key)
    if isinstance(cached, dict):
      try:
        sanitized_cached = _sanitize_insight_text_payload(cached, labels_map, rows, columns)
        linted_cached = _lint_insight_text_payload(
          sanitized_cached,
          typed_facts=typed_facts,
          derived_facts=derived_facts,
        )
        return InsightResponse(**linted_cached)
      except Exception:
        pass

    user_payload = _build_insight_user_payload(
      question=question,
      sql=sql,
      rows=rows,
      tables=tables,
      labels_map=labels_map,
      force_mode=force_mode,
      computed_metrics=computed_metrics,
      evidence_facts=evidence_facts,
      typed_facts=typed_facts,
      derived_facts=derived_facts,
      persona=persona_hint,
    )

    try:
      insight = await generate_structured_output(
        kind="insight",
        system_prompt=insight_system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        model_type=InsightResponse,
        temperature=0.2,
        schema_name="insight_response",
        force_mode=force_mode,
      )
      payload = insight.model_dump()
    except Exception:
      fallback_prompt = _build_fallback_insight_prompt(
        question=question,
        sql=sql,
        rows=rows,
        labels_map=labels_map,
        typed_facts=typed_facts,
        derived_facts=derived_facts,
      )
      fallback_force_mode = force_mode if settings.production_upgrades_enabled or settings.ENABLE_INSIGHT_FALLBACK_FORCE_MODE else None
      payload = await llm_generate_insight(
        insight_system_prompt,
        fallback_prompt,
        force_mode=fallback_force_mode,
      )

    payload = _sanitize_insight_text_payload(payload, labels_map, rows, columns)
    payload = _lint_insight_text_payload(
      payload,
      typed_facts=typed_facts,
      derived_facts=derived_facts,
    )

    if "actions" not in payload:
      payload["actions"] = []

    payload["actions"] = payload["actions"][:3]
    payload["data_sources"] = tables

    try:
      result = InsightResponse(**payload)
      set_named_cache(
        "insight",
        cache_key,
        result.model_dump(),
        ttl=max(300, int(settings.CACHE_TTL_SECONDS // 2)),
      )
      return result
    except Exception:
      return InsightResponse(
        summary="Không thể phân tích dữ liệu",
        trends=[],
        anomalies=[],
        causes=[],
        actions=[],
        confidence=0.0,
        data_sources=tables,
      )
