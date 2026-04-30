from llm import generate_insight as llm_generate_insight
from llm import generate_structured_output
from schemas import InsightResponse, ChartConfig, ChartSelection
from semantic import field_label, field_labels
from config import settings
import json
import re
from typing import Any

INSIGHT_SYSTEM_PROMPT = """Bạn là trợ lý dữ liệu thông minh cho các Giám đốc tại PTSC.
Dựa vào CÂU HỎI và KẾT QUẢ DỮ LIỆU (JSON) bên dưới, hãy tạo báo cáo phân tích chi tiết.

Quy tắc BẮT BUỘC:
- Trả về ĐÚNG CẤU TRÚC JSON được yêu cầu, KHÔNG dùng markdown ngoài block `json`.
- Sử dụng tiếng Việt (vi-VN).
- Trong câu chữ phân tích (summary/trends/anomalies/causes/actions.title), luôn dùng tên nghiệp vụ tiếng Việt từ field_labels nếu có.
- KHÔNG hiển thị tên field kỹ thuật dạng snake_case (ví dụ: contract_name, billing_gap) trong câu phân tích.
- Nếu có "delay_flag" = 1, đưa vào anolamies và cảnh báo trễ tiến độ.
- Nếu có billing thấp, nêu rõ nguyên nhân/biện pháp.
- ActionItem phải có priority (high/medium/low) và type (task/alert/report).
- KHÔNG BỊA SỐ.
- Nếu payload có computed_metrics.top_item_share_percent thì summary phải nêu rõ nhóm đứng đầu và tỷ trọng % doanh thu/giá trị tương ứng.

Cấu trúc Output JSON:
{
  "summary": "1-2 câu tóm tắt",
  "trends": ["xu hướng 1", "xu hướng 2"],
  "anomalies": ["bất thường 1"],
  "causes": ["nguyên nhân 1"],
  "actions": [{"title": "Làm gì đó", "type": "task|alert|report", "priority": "high|medium|low", "target_id": "Mã hợp đồng/dự án nếu có"}],
  "confidence": 0.9,
  "data_sources": ["tên bảng thực tế sử dụng"]
}
"""

CHART_SYSTEM_PROMPT = """Bạn là chuyên gia trực quan hóa dữ liệu cho ORCA (Operational Real-time Chat Analytics).
Mục tiêu: đề xuất danh sách biểu đồ phù hợp nhất theo câu hỏi của user và kết quả dữ liệu truy vấn.

Quy tắc bắt buộc:
- Trả về JSON thuần, KHÔNG markdown.
- Chọn số lượng biểu đồ linh hoạt theo câu hỏi: tối thiểu 1, tối đa 4 biểu đồ.
- Chỉ dùng các loại biểu đồ hợp lệ: line, bar, pie, combo, area.
- Mỗi biểu đồ phải có đầy đủ: type, x_key, y_keys, title, description, colors.
- x_key và y_keys phải là cột có trong dữ liệu.
- y_keys chỉ chứa cột số; pie chỉ cần 1 y_key.
- description phải ngắn gọn, giải thích ý nghĩa chính của biểu đồ.
- title/description phải dùng tên nghiệp vụ tiếng Việt từ field_labels nếu có.
- x_key và y_keys vẫn giữ nguyên tên field kỹ thuật để frontend render đúng dữ liệu.
- KHÔNG đưa tên field kỹ thuật dạng snake_case vào title/description.
- KHÔNG bịa cột.

JSON output:
{
  "charts": [
  {
    "type": "line|bar|pie|combo|area",
    "x_key": "ten_cot_x",
    "y_keys": ["cot_so_1", "cot_so_2"],
    "title": "Tiêu đề biểu đồ",
    "description": "Mô tả ngắn gọn cho biểu đồ",
    "colors": ["#1E3A5F", "#F59E0B", "#3B82F6"]
  }
  ]
}
"""

DEFAULT_CHART_COLORS = ["#1E3A5F", "#F59E0B", "#3B82F6", "#22C55E", "#EF4444"]
ALLOWED_CHART_TYPES = {"line", "bar", "pie", "combo", "area"}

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
    pattern = rf"(?<![A-Za-z0-9_]){re.escape(key)}(?![A-Za-z0-9_])"
    normalized = re.sub(pattern, label, normalized, flags=re.IGNORECASE)
  return normalized


def _sanitize_insight_text_payload(payload: dict[str, Any], labels_map: dict[str, str]) -> dict[str, Any]:
  if not isinstance(payload, dict) or not labels_map:
    return payload

  for key in ("summary",):
    if isinstance(payload.get(key), str):
      payload[key] = _replace_technical_field_names(payload[key], labels_map)

  for key in ("trends", "anomalies", "causes"):
    items = payload.get(key)
    if isinstance(items, list):
      payload[key] = [
        _replace_technical_field_names(item, labels_map) if isinstance(item, str) else item
        for item in items
      ]

  actions = payload.get("actions")
  if isinstance(actions, list):
    for action in actions:
      if isinstance(action, dict) and isinstance(action.get("title"), str):
        action["title"] = _replace_technical_field_names(action["title"], labels_map)

  return payload


def _numeric_columns(rows: list[dict[str, Any]], columns: list[str]) -> list[str]:
  return [col for col in columns if any(isinstance(row.get(col), (int, float)) for row in rows)]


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
  abs_value = abs(value)
  if abs_value >= 1_000_000_000:
    return f"{value / 1_000_000_000:.2f} tỷ"
  if abs_value >= 1_000_000:
    return f"{value / 1_000_000:.2f} triệu"
  if abs_value >= 1_000:
    return f"{value:,.0f}".replace(",", ".")
  if value.is_integer():
    return str(int(value))
  return f"{value:.2f}"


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

  if not y_keys:
    return f"Biểu đồ thể hiện dữ liệu theo {x_label}."

  primary_key = y_keys[0]
  primary_label = y_labels[0] if y_labels else field_label(primary_key)
  primary_points = _series_points(rows, x_key, primary_key)
  if not primary_points:
    return f"Biểu đồ thể hiện {', '.join(y_labels)} theo {x_label}."

  primary_values = [value for _, value in primary_points]
  min_index = min(range(len(primary_values)), key=lambda idx: primary_values[idx])
  max_index = max(range(len(primary_values)), key=lambda idx: primary_values[idx])
  min_label, min_value = primary_points[min_index]
  max_label, max_value = primary_points[max_index]

  if chart_type == "pie":
    total = sum(primary_values)
    top_share = (max_value / total * 100) if total else 0
    return (
      f"Biểu đồ cơ cấu {primary_label} theo {x_label}: tổng đạt {_format_metric(total)}, "
      f"nhóm cao nhất là {max_label} với {_format_metric(max_value)} ({top_share:.1f}%)."
    )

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
    f"Biểu đồ thể hiện {', '.join(y_labels)} theo {x_label}. "
    f"{primary_label} dao động từ {_format_metric(min_value)} ({min_label}) đến {_format_metric(max_value)} ({max_label}); "
    f"so với điểm đầu {first_label}, điểm cuối {last_label} {trend_phrase}."
  )

  if len(y_keys) >= 2:
    secondary_key = y_keys[1]
    secondary_label = y_labels[1] if len(y_labels) >= 2 else field_label(secondary_key)
    secondary_points = _series_points(rows, x_key, secondary_key)
    if secondary_points:
      secondary_values = [value for _, value in secondary_points]
      description += (
        f" {secondary_label} nằm trong khoảng "
        f"{_format_metric(min(secondary_values))} - {_format_metric(max(secondary_values))}."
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

  if not y_keys:
    fallback = [col for col in numeric_cols if col != x_key]
    if fallback:
      y_keys = [fallback[0]]

  if chart_type == "pie":
    y_keys = y_keys[:1]
  elif chart_type == "combo":
    y_keys = y_keys[:2]
  else:
    y_keys = y_keys[:3]

  if not y_keys:
    return None

  title = str(raw_chart.get("title", "")).strip() or f"Biểu đồ {labels_map.get(x_key, field_label(x_key))}"
  title = _replace_technical_field_names(title, labels_map)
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

  return ChartConfig(
    type=chart_type,
    x_key=x_key,
    y_keys=y_keys,
    title=title,
    description=description,
    colors=colors,
  )


def _fallback_chart_configs(
  question: str,
  rows: list[dict],
  columns: list[str],
  labels_map: dict[str, str],
) -> list[ChartConfig]:
  if not rows or not columns:
    return []

  numeric_cols = _numeric_columns(rows, columns)
  if not numeric_cols:
    return []

  x_key = columns[0]
  x_lower = x_key.lower()
  is_time_axis = any(token in x_lower for token in ["date", "month", "thang", "ngay", "year"])

  charts: list[ChartConfig] = []

  primary_type = "line" if is_time_axis else "bar"
  charts.append(
    ChartConfig(
      type=primary_type,
      x_key=x_key,
      y_keys=[numeric_cols[0]],
      title="Xu hướng chỉ số chính",
      description=_build_chart_description(primary_type, x_key, [numeric_cols[0]], rows, labels_map),
      colors=DEFAULT_CHART_COLORS,
    )
  )

  if len(numeric_cols) >= 2:
    second_type = "combo" if is_time_axis else "bar"
    charts.append(
      ChartConfig(
        type=second_type,
        x_key=x_key,
        y_keys=numeric_cols[:2],
        title="So sánh các chỉ số chính",
        description=_build_chart_description(second_type, x_key, numeric_cols[:2], rows, labels_map),
        colors=DEFAULT_CHART_COLORS,
      )
    )

  if len(rows) <= 8:
    charts.append(
      ChartConfig(
        type="pie",
        x_key=x_key,
        y_keys=[numeric_cols[0]],
        title="Cơ cấu theo nhóm",
        description=_build_chart_description("pie", x_key, [numeric_cols[0]], rows, labels_map),
        colors=DEFAULT_CHART_COLORS,
      )
    )

  q_lower = question.lower()
  if "tiến độ" in q_lower and len(numeric_cols) >= 1:
    charts.append(
      ChartConfig(
        type="area",
        x_key=x_key,
        y_keys=[numeric_cols[0]],
        title="Diễn tiến tích lũy",
        description=_build_chart_description("area", x_key, [numeric_cols[0]], rows, labels_map),
        colors=DEFAULT_CHART_COLORS,
      )
    )

  return charts[:4]


async def generate_chart_configs(
  question: str,
  sql: str,
  rows: list[dict],
  columns: list[str],
  tables: list[str],
) -> list[ChartConfig]:
  if not rows or not columns:
    return []

  numeric_cols = _numeric_columns(rows, columns)
  if not numeric_cols:
    return []
  labels_map = field_labels(columns)

  force_mode = _select_generation_mode(question, rows, columns, kind="charts")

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
      max_validation_retries=1,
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
    return charts

  return _fallback_chart_configs(question, rows, columns, labels_map)

async def generate_insight_payload(question: str, sql: str, rows: list[dict], tables: list[str]) -> InsightResponse:
    columns = list(rows[0].keys()) if rows else []
    labels_map = field_labels(columns)
    force_mode = _select_generation_mode(question, rows, columns, kind="insight")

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

    user_payload = {
      "question": question,
      "sql": sql,
      "field_labels": labels_map,
      "result_sample": rows[: min(25, len(rows))],
      "computed_metrics": computed_metrics,
      "tables": tables,
      "force_mode": force_mode,
    }

    try:
      insight = await generate_structured_output(
        kind="insight",
        system_prompt=INSIGHT_SYSTEM_PROMPT,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        model_type=InsightResponse,
        temperature=0.2,
        schema_name="insight_response",
        force_mode=force_mode,
        max_validation_retries=1,
      )
      payload = insight.model_dump()
    except Exception:
      fallback_prompt = (
        f"CÂU HỎI: {question}\n\n"
        f"FIELD_LABELS: {json.dumps(labels_map, ensure_ascii=False)}\n\n"
        f"SQL SỬ DỤNG: {sql}\n\n"
        f"KẾT QUẢ: {json.dumps(rows[:10], ensure_ascii=False)}"
      )
      fallback_force_mode = force_mode if settings.production_upgrades_enabled or settings.ENABLE_INSIGHT_FALLBACK_FORCE_MODE else None
      payload = await llm_generate_insight(INSIGHT_SYSTEM_PROMPT, fallback_prompt, force_mode=fallback_force_mode)

    payload = _sanitize_insight_text_payload(payload, labels_map)

    if "actions" not in payload:
      payload["actions"] = []

    payload["actions"] = payload["actions"][:3]
    payload["data_sources"] = tables

    try:
      return InsightResponse(**payload)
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
