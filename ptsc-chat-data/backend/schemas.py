from pydantic import BaseModel, Field
from typing import Literal, Optional, Any

class EntityResolution(BaseModel):
    raw_input: str
    canonical: str
    entity_type: Literal[
        "business_unit",
        "customer",
        "service_type",
        "employee",
        "vendor",
        "asset",
        "project",
        "contract",
        "work_package",
    ]
    confidence: float
    resolution_method: Literal["alias", "fuzzy", "exact"]

class ActionItem(BaseModel):
    title: str
    type: Literal["task", "alert", "report"]
    priority: Literal["high", "medium", "low"]
    target_id: Optional[str] = None

class InsightResponse(BaseModel):
    summary: str
    trends: list[str]
    anomalies: list[str]
    causes: list[str]
    actions: list[ActionItem]
    confidence: float
    data_sources: list[str]

class ChartConfig(BaseModel):
    type: Literal["line", "bar", "pie", "combo", "area"]
    x_key: str
    y_keys: list[str]
    title: str
    description: str
    colors: list[str]


class ChartSelection(BaseModel):
    charts: list[ChartConfig]


class RequestIntentDecision(BaseModel):
    request_intent: Literal[
        "analytics_query",
        "mixed_sql_rag_unsupported",
        "document_lookup",
        "greeting_or_help",
        "out_of_scope",
    ]
    confidence: float = 1.0
    reason: str = ""
    blocked: bool = False
    suggested_questions: list[str] = Field(default_factory=list)


class RagSearchRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    doc_types: list[str] = Field(default_factory=list)
    department: str = ""
    project_ids: list[str] = Field(default_factory=list)
    top_k: int = Field(default=5, ge=1, le=20)


class RagSearchHit(BaseModel):
    doc_id: str
    chunk_id: str
    title: str
    doc_type: str
    source_path: str
    doc_date: Optional[str] = None
    page: Optional[int] = None
    section: str = ""
    content: str
    score: float
    text_score: float = 0.0
    citation: str


class RagSearchResponse(BaseModel):
    question: str
    hits: list[RagSearchHit]


class MetricUnit(BaseModel):
    family: Literal["currency_vnd", "ratio", "percentage", "count", "identifier", "text"]
    raw_value: Optional[float] = None
    raw_text: Optional[str] = None
    display_value: str = ""
    raw_display_value: str = ""
    unit: str = ""
    scale: float = 1.0
    precision: int = 2
    already_scaled: bool = False


class QueryPlan(BaseModel):
    intent: Literal[
        "business_unit",
        "customer",
        "service_type",
        "employee",
        "vendor",
        "asset",
        "project",
        "contract",
        "work_package",
        "generic",
    ] = "generic"
    query_mode: Literal["ranking", "comparison", "trend", "risk", "breakdown", "generic"] = "generic"
    strategy: Literal["deterministic", "llm"] = "llm"
    complexity: Literal["low", "medium", "hard"] = "medium"
    detail_level: Literal["summary", "detail"] = "summary"
    dimensions: list[str] = []
    kpis: list[str] = []
    ranking_metric: Optional[str] = None
    requested_fields: list[str] = []
    coverage_profile: list[str] = []
    time_grain: Literal["month", "quarter", "year", "none"] = "none"
    limit: int = 20
    hard_reasoning: bool = False
    rationale: str = ""


class StageMetric(BaseModel):
    stage: str
    latency_ms: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    llm_calls: int = 0
    models: list[str] = Field(default_factory=list)
    pricing_source: str = ""
    unit_price_used: dict[str, float] = Field(default_factory=dict)


class ObservabilitySummary(BaseModel):
    trace_id: str
    total_latency_ms: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    stage_metrics: list[StageMetric] = Field(default_factory=list)


class EvalCaseResult(BaseModel):
    question: str
    passed: bool
    score: float = 0.0
    checks: dict[str, bool] = Field(default_factory=dict)
    detail: Optional[str] = None
    latency_ms: int = 0


class EvalSuiteResult(BaseModel):
    name: str
    total: int
    passed: int
    pass_rate: float
    cases: list[EvalCaseResult] = Field(default_factory=list)


class EvalRunResult(BaseModel):
    ts: str
    overall_pass_rate: float
    golden: EvalSuiteResult
    sql_correctness: EvalSuiteResult


class QueryLogEntry(BaseModel):
    ts: str
    query_id: Optional[str] = None
    question: str = ""
    question_hash: str
    session_hash: str
    tables_used: list[str] = Field(default_factory=list)
    latency_ms: int
    cached: bool
    query_mode: Optional[str] = None
    planner_profile: Optional[str] = None
    plan_violations: list[str] = Field(default_factory=list)
    correction_attempts: int = 0
    correction_reasons: list[str] = Field(default_factory=list)
    sql_generation_attempts: int = 0
    planner_llm_calls: int = 0
    sql_retry_count: int = 0
    schema_validation_failures: int = 0
    sql_timeout: int = 0
    request_intent: Optional[RequestIntentDecision] = None
    observability: Optional[ObservabilitySummary] = None


class LogsSummary(BaseModel):
    total_queries: int = 0
    avg_latency_ms: float = 0.0
    p50_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    avg_tokens: float = 0.0
    avg_cost_usd: float = 0.0
    cache_hit_ratio: float = 0.0
    llm_query_ratio: float = 0.0
    top_failure_patterns: list[dict[str, Any]] = Field(default_factory=list)
    feedback_total: int = 0
    feedback_positive: int = 0
    feedback_negative: int = 0
    feedback_positive_rate: float = 0.0
    # P1/D2: LLM cost rollup served straight from `audit_log` (D1 added the
    # cost columns so PM can track budget without having to mine JSONL traces).
    cost_total_usd_today: float = 0.0
    cost_total_usd_7d: float = 0.0
    cost_per_query_today: float = 0.0
    cost_by_tier_today: dict[str, float] = Field(default_factory=dict)
    cost_by_tier_7d: dict[str, float] = Field(default_factory=dict)
    decision_mode_counts: dict[str, int] = Field(default_factory=dict)
    cache_layer_counts: dict[str, int] = Field(default_factory=dict)


class LogsResponse(BaseModel):
    items: list[QueryLogEntry] = Field(default_factory=list)
    summary: LogsSummary
    latest_eval: Optional[EvalRunResult] = None


class ScopeDebug(BaseModel):
    source_entity_type: Optional[str] = None
    source_entity_set_id: Optional[str] = None
    source_key_field: Optional[str] = None
    source_values_count: int = 0
    source_values_preview: list[str] = Field(default_factory=list)
    target_entity_type: Optional[str] = None
    operation: Optional[str] = None


class ScopeSnapshotDebug(BaseModel):
    entity_type: Optional[str] = None
    entity_set_id: Optional[str] = None
    key_field: Optional[str] = None
    value_field: Optional[str] = None
    count: int = 0
    preview: list[str] = Field(default_factory=list)


class LineageDebug(BaseModel):
    source_turn_id: Optional[str] = None
    relationship_path: list[str] = Field(default_factory=list)
    must_preserve_source_columns: list[str] = Field(default_factory=list)


class FilterAppliedDebug(BaseModel):
    applied: bool = False
    filter_field: Optional[str] = None
    value_count: int = 0
    sql_contains_filter_field: bool = False


class FilterAppliedItemDebug(BaseModel):
    scope_role: Optional[str] = None
    filter_field: Optional[str] = None
    value_count: int = 0
    sql_contains_filter_field: bool = False
    applied: bool = False


class AmbiguityDebug(BaseModel):
    is_ambiguous: bool = False
    requires_clarification: bool = False
    confidence: float = 1.0
    confidence_gap: float = 1.0
    reason: str = ""
    candidates: list[dict[str, Any]] = Field(default_factory=list)


class QueryDebugMetadata(BaseModel):
    answer_scope: ScopeDebug = Field(default_factory=ScopeDebug)
    source_scope: ScopeSnapshotDebug = Field(default_factory=ScopeSnapshotDebug)
    anchor_scope: ScopeSnapshotDebug = Field(default_factory=ScopeSnapshotDebug)
    lineage: LineageDebug = Field(default_factory=LineageDebug)
    filter_applied: FilterAppliedDebug = Field(default_factory=FilterAppliedDebug)
    filters_applied: list[FilterAppliedItemDebug] = Field(default_factory=list)
    ambiguity: Optional[AmbiguityDebug] = None


class DecisionLayerMetadata(BaseModel):
    mode: Literal["auto", "auto_with_explain", "clarification"]
    confidence: float = 1.0
    explanation: str = ""
    options: list[str] = Field(default_factory=list)


class ClarificationOption(BaseModel):
    id: str
    label: str
    entity_type: Optional[str] = None
    confidence: float = 0.0


class ClarificationResponse(BaseModel):
    detail: str
    options: list[ClarificationOption] = Field(default_factory=list)


class QueryResponse(BaseModel):
    query_id: str = ""
    question: str
    sql: str
    columns: list[str]
    column_labels: dict[str, str] = Field(default_factory=dict)
    rows: list[dict[str, Any]]
    charts: list[ChartConfig]
    chart_config: Optional[ChartConfig] = None
    insight: InsightResponse
    entity_resolutions: list[EntityResolution]
    cached: bool
    latency_ms: int
    query_mode: Optional[str] = None
    planner: Optional[QueryPlan] = None
    observability: Optional[ObservabilitySummary] = None
    debug_metadata: Optional[QueryDebugMetadata] = None
    request_intent: Optional[RequestIntentDecision] = None
    direct_response: Optional[str] = None
    unit_metadata: dict[str, MetricUnit] = Field(default_factory=dict)
    user_id: str = ""
    user_role: str = ""
    rbac_filters_applied: list[dict[str, Any]] = Field(default_factory=list)
    decision: Optional[DecisionLayerMetadata] = None
    rag_hits: list[RagSearchHit] = Field(default_factory=list)
    response_type: Literal["analytics", "rag", "direct"] = "analytics"


class PublicRagSearchHit(BaseModel):
    title: str
    doc_type: str
    doc_date: Optional[str] = None
    page: Optional[int] = None
    section: str = ""
    content: str
    score: float
    citation: str


class PublicQueryResponse(BaseModel):
    query_id: str = ""
    question: str
    columns: list[str]
    column_labels: dict[str, str] = Field(default_factory=dict)
    rows: list[dict[str, Any]]
    charts: list[ChartConfig]
    chart_config: Optional[ChartConfig] = None
    insight: InsightResponse
    cached: bool
    latency_ms: int
    query_mode: Optional[str] = None
    request_intent: Optional[RequestIntentDecision] = None
    direct_response: Optional[str] = None
    rag_hits: list[PublicRagSearchHit] = Field(default_factory=list)
    response_type: Literal["analytics", "rag", "direct"] = "analytics"


class StreamEnvelope(BaseModel):
    event: Literal["request_intent", "message", "table", "insight", "charts", "done", "error"]
    data: dict[str, Any]

class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    session_id: str = Field(..., min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")

class FeedbackRequest(BaseModel):
    query_id: str = Field(..., min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    rating: Literal["up", "down"]
    reason: Optional[str] = Field(default=None, max_length=1000)


class FeedbackResponse(BaseModel):
    ok: bool
    query_id: str
    rating: Literal["up", "down"]


class TaskRequest(BaseModel):
    action: ActionItem


class ChatSessionSummary(BaseModel):
    id: str
    title: str
    first_question: Optional[str] = None
    created_at: str
    updated_at: str
    message_count: int = 0


class ChatSessionDetail(ChatSessionSummary):
    messages: list[dict[str, Any]] = Field(default_factory=list)


class ChatSessionUpsertRequest(BaseModel):
    id: str = Field(..., min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    title: str = Field(..., min_length=1, max_length=200)
    first_question: Optional[str] = Field(default=None, max_length=2000)
    messages: list[dict[str, Any]] = Field(default_factory=list)


class ChatSessionRenameRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


class ChatSessionListResponse(BaseModel):
    sessions: list[ChatSessionSummary] = Field(default_factory=list)
