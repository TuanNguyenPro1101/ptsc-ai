from pydantic import BaseModel, Field
from typing import Literal, Optional, Any

class EntityResolution(BaseModel):
    raw_input: str
    canonical: str
    entity_type: Literal["project", "contract", "customer", "asset"]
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


class QueryPlan(BaseModel):
    intent: Literal["customer", "project", "contract", "generic"] = "generic"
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
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    llm_calls: int = 0
    models: list[str] = Field(default_factory=list)


class ObservabilitySummary(BaseModel):
    trace_id: str
    total_latency_ms: int = 0
    input_tokens: int = 0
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
    observability: Optional[ObservabilitySummary] = None


class LogsSummary(BaseModel):
    total_queries: int = 0
    avg_latency_ms: float = 0.0
    avg_tokens: float = 0.0
    avg_cost_usd: float = 0.0
    cache_hit_ratio: float = 0.0


class LogsResponse(BaseModel):
    items: list[QueryLogEntry] = Field(default_factory=list)
    summary: LogsSummary
    latest_eval: Optional[EvalRunResult] = None

class QueryResponse(BaseModel):
    question: str
    sql: str
    columns: list[str]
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


class StreamEnvelope(BaseModel):
    event: Literal["table", "insight", "charts", "done", "error"]
    data: dict[str, Any]

class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    session_id: str = Field(..., min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")

class TaskRequest(BaseModel):
    action: ActionItem
