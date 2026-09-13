from pydantic import BaseModel, Field
from typing import Literal, Optional, Any
import hashlib
import datetime


class EvidenceSource(BaseModel):
    type: Literal["table", "document", "view"]
    name: str
    role: str = ""
    semantic_version: str = ""


class EvidencePackage(BaseModel):
    """Trust Layer v1 — reproducible evidence attached to every QueryResponse."""
    sources: list[EvidenceSource] = Field(default_factory=list)
    sql_lineage: Optional[str] = None
    rag_chunks: Optional[list[dict[str, Any]]] = None
    confidence: float = 1.0
    reproducibility_token: str = ""
    policy_status: dict[str, Any] = Field(default_factory=dict)
    cache_key_version: str = ""
    generated_at: str = ""

    @staticmethod
    def build(
        *,
        sql: Optional[str],
        question: str,
        schema_version: str,
        cache_key_version: str,
        persona_id: Optional[str],
        source_tables: list[str],
        rag_chunks: Optional[list[dict[str, Any]]] = None,
        pii_masked: bool = False,
        rbac_role: str = "",
        cache_layer: str = "miss",
    ) -> "EvidencePackage":
        sources = [
            EvidenceSource(type="table", name=t, role="query_source")
            for t in source_tables
        ]
        token_input = "|".join([
            sql or "",
            question.strip().lower(),
            schema_version,
            cache_key_version,
            persona_id or "",
        ])
        token = hashlib.sha256(token_input.encode()).hexdigest()
        confidence = 1.0 if sql else (0.7 if rag_chunks else 0.5)
        return EvidencePackage(
            sources=sources,
            sql_lineage=sql,
            rag_chunks=rag_chunks,
            confidence=confidence,
            reproducibility_token=token,
            policy_status={
                "pii_masked": pii_masked,
                "rbac_role": rbac_role,
                "allowed_tables": source_tables,
                "cache_layer": cache_layer,
            },
            cache_key_version=cache_key_version,
            generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        )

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
    resolution_method: Literal["alias", "fuzzy", "exact", "org_memory_alias"]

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
    # C2 (Phase 2): drill-down support.
    # drillable=True means clicking a bar/segment triggers a finer-grain pipeline query.
    # drill_dim is the dimension to drill into (e.g. "business_unit", "month").
    # Absent / drillable=False → legacy behaviour unchanged (backward-compat).
    drillable: bool = False
    drill_dim: Optional[str] = None
    # brushable=True (time-series line/area) means selecting a range re-queries
    # that window through the pipeline. Additive / default-off → backward-compat.
    brushable: bool = False
    # Rows to plot when they are NOT the answer's own table — e.g. the PMO
    # breakdown derived behind a scalar answer. None (the default) keeps the
    # existing contract: the chart is drawn from the response rows.
    data: Optional[list[dict[str, Any]]] = None
    # Display names for this chart's own keys, merged over the response's
    # column_labels — those only cover the answer's table columns.
    labels: Optional[dict[str, str]] = None
    # Optional presentation grammar. Missing fields preserve the legacy chart
    # contract and rendering behaviour.
    orientation: Optional[Literal["vertical", "horizontal"]] = None
    takeaway: Optional[str] = None
    highlight: Optional[list[str]] = None
    reference: Optional[dict[str, Any]] = None
    source_note: Optional[str] = None


class ChartSelection(BaseModel):
    charts: list[ChartConfig]


class RequestIntentDecision(BaseModel):
    request_intent: Literal[
        "analytics_query",
        "document_lookup",
        "web_company_fusion",
        "greeting_or_help",
        "out_of_scope",
    ]
    confidence: float = 1.0
    reason: str = ""
    blocked: bool = False
    suggested_questions: list[str] = Field(default_factory=list)
    secondary_intent: Optional[str] = None
    hybrid_mode: bool = False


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
    source_kind: Literal["sql", "document"] = "document"
    source_path: str
    doc_date: Optional[str] = None
    page: Optional[int] = None
    section: str = ""
    content: str
    score: float
    vector_score: float = 0.0
    text_score: float = 0.0
    fusion_score: float = 0.0
    reranker_score: Optional[float] = None
    reranker_applied: bool = False
    rerank_mode: str = ""
    citation: str


class RagSearchResponse(BaseModel):
    question: str
    hits: list[RagSearchHit]


class ExternalSourceHit(BaseModel):
    title: str
    url: str
    domain: str
    excerpt: str = ""
    confidence: float = 0.0
    published_at: Optional[str] = None
    source_type: Literal["web"] = "web"


class OrgFeatureSettingState(BaseModel):
    feature_key: Literal["web_search", "ai_excel_import"]
    allowed: bool
    enabled: bool
    locked_reason: Optional[str] = None
    required_tiers: list[str] = Field(default_factory=list)
    org_tier: str = ""
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None


class OrgFeatureSettingsResponse(BaseModel):
    org_id: str
    web_search: OrgFeatureSettingState
    ai_excel_import: OrgFeatureSettingState


class OrgFeatureSettingUpdateRequest(BaseModel):
    enabled: bool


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
    time_grain: Literal["day", "month", "quarter", "year", "none"] = "none"
    limit: int = 20
    hard_reasoning: bool = False
    rationale: str = ""
    decomposition: Optional["DecompositionPlan"] = None
    # T2 honest-abstain: set when the question asks for an out-of-schema measure
    # (emissions/payroll/CSAT/safety). Additive + default-off → backward-compatible;
    # the deterministic builder returns no SQL and the pipeline short-circuits to a
    # low-confidence capability-gap response instead of confidently answering.
    abstain: bool = False
    abstain_reason: str = ""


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
    external_sources: list[ExternalSourceHit] = Field(default_factory=list)
    response_type: Literal["analytics", "rag", "direct", "web_fusion"] = "analytics"
    web_search_status: Optional[Literal["enabled", "off", "locked", "failed"]] = None
    web_search_notice: Optional[str] = None
    dataset_version: str = ""
    # #7: set when a current-period query ("... tháng này") was empty and the
    # result shown is the latest available period instead. Rendered as a banner.
    data_period_notice: Optional[str] = None
    investigation_supported: Optional[bool] = None
    investigation_period: Optional[str] = None
    evidence: Optional[EvidencePackage] = None


class PublicRagSearchHit(BaseModel):
    title: str
    doc_type: str
    source_kind: Literal["sql", "document"] = "document"
    doc_date: Optional[str] = None
    page: Optional[int] = None
    section: str = ""
    content: str
    score: float
    vector_score: float = 0.0
    text_score: float = 0.0
    fusion_score: float = 0.0
    reranker_score: Optional[float] = None
    reranker_applied: bool = False
    rerank_mode: str = ""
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
    external_sources: list[ExternalSourceHit] = Field(default_factory=list)
    response_type: Literal["analytics", "rag", "direct", "web_fusion"] = "analytics"
    web_search_status: Optional[Literal["enabled", "off", "locked", "failed"]] = None
    web_search_notice: Optional[str] = None
    dataset_version: str = ""
    data_period_notice: Optional[str] = None


class StreamEnvelope(BaseModel):
    event: Literal[
        "request_intent",
        "message",
        "rag_sources",
        "web_sources",
        "table",
        "insight",
        "insight_summary_delta",
        "charts",
        "done",
        "error",
    ]
    data: dict[str, Any]

class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    session_id: str = Field(..., min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    persona_id: Optional[str] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    web_search_mode: Literal["auto", "off"] = "auto"
    clarification_entity_set_id: Optional[str] = Field(
        default=None,
        max_length=128,
        pattern=r"^[A-Za-z0-9_.:-]+$",
    )


class PersonaItem(BaseModel):
    id: str
    label: str
    focus: list[str] = Field(default_factory=list)
    narrative_style: str = ""
    default_period: Optional[str] = None
    default_metrics: list[str] = Field(default_factory=list)
    time_horizon: Optional[str] = None
    decision_context: Optional[str] = None
    example_insight: Optional[str] = None


class PersonaListResponse(BaseModel):
    template: str
    personas: list[PersonaItem]

class FeedbackRequest(BaseModel):
    query_id: str = Field(..., min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    rating: Literal["up", "down"]
    reason: Optional[str] = Field(default=None, max_length=1000)
    query_mode: Optional[str] = Field(default=None, max_length=100)
    answer_preview: Optional[str] = Field(default=None, max_length=2000)


class FeedbackResponse(BaseModel):
    ok: bool
    query_id: str
    rating: Literal["up", "down"]


class AuthStatusResponse(BaseModel):
    authenticated: bool
    auth_enabled: bool
    auth_mode: str
    source: str = "anonymous"
    user_id: str = ""
    role: str = ""
    department: str = ""
    org_id: str = "default"
    email: str = ""


class AuthPostSignupRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=200)
    email: Optional[str] = Field(default=None, max_length=320)
    org_id: Optional[str] = Field(default=None, max_length=63, pattern=r"^[A-Za-z0-9_-]+$")
    org_name: Optional[str] = Field(default=None, max_length=200)
    industry: str = Field(default="heavy_industry", max_length=100)
    role: Literal["admin", "analyst", "viewer", "trial"] = "admin"
    plan: str = Field(default="trial", max_length=50)


class OrgMemberRecord(BaseModel):
    org_id: str
    user_id: str
    user_email: Optional[str] = None
    role: str
    invited_by: Optional[str] = None
    invited_at: Optional[str] = None
    invite_pending: bool = False
    joined_at: str
    welcome_email_sent_at: Optional[str] = None


class OrgSummaryResponse(BaseModel):
    org_id: str
    org_name: str
    industry: str
    role: Optional[str] = None
    is_pre_invited: Optional[bool] = None
    company_size: Optional[str] = None
    country: Optional[str] = None
    phone: Optional[str] = None
    onboarding_completed_at: Optional[str] = None
    setup_step: Optional[str] = None
    setup_template: Optional[str] = None
    setup_updated_at: Optional[str] = None
    active_import_batch_id: Optional[str] = None
    active_sqlite_db_path: Optional[str] = None
    active_import_source_path: Optional[str] = None
    active_imported_at: Optional[str] = None
    plan: str
    billing_status: Optional[str] = None
    billing_currency: Optional[str] = None
    stripe_customer_id: Optional[str] = None
    stripe_subscription_id: Optional[str] = None
    billing_email: Optional[str] = None
    plan_updated_at: Optional[str] = None
    trial_started_at: Optional[str] = None
    trial_ends_at: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    discount_code: Optional[str] = None
    discount_applied_at: Optional[str] = None
    pilot_expires_at: Optional[str] = None
    payment_method_added_at: Optional[str] = None
    trial_query_count: int = 0
    vn_company_legal_name: Optional[str] = None
    vn_tax_code: Optional[str] = None
    vn_tax_address: Optional[str] = None
    # vn_vat_rate stored as REAL fraction (0.10 = 10%) per locked decision 2026-05-16.
    vn_vat_rate: Optional[float] = None
    vn_invoice_email: Optional[str] = None
    audit_retention_days: Optional[int] = None
    # Activation key model (VN Year 1)
    activation_key: Optional[str] = None
    tier: Optional[str] = None
    seat_limit: Optional[int] = None
    activated_at: Optional[str] = None


class OrgActivationRequest(BaseModel):
    key: str = Field(..., min_length=10, max_length=40, description="Activation key in ORCA-TIER-XXXXXXXX format")


class OrgActivationResponse(BaseModel):
    org_id: str
    tier: str
    seat_limit: int
    plan: str
    activated_at: str
    features: list[str]


class OrgReadinessResponse(BaseModel):
    is_ready: bool
    template_applied: bool
    has_data: bool
    missing_steps: list[str] = Field(default_factory=list)
    checked_at: str


class OrgSetupStateResponse(BaseModel):
    org_id: str
    setup_step: str = "template"
    setup_template: Optional[str] = None
    setup_updated_at: Optional[str] = None
    onboarding_completed_at: Optional[str] = None


class OrgSetupStateUpdateRequest(BaseModel):
    setup_step: Optional[str] = Field(default=None, max_length=50)
    setup_template: Optional[str] = Field(default=None, max_length=100)
    onboarding_completed: Optional[bool] = None


class VnTaxUpdateRequest(BaseModel):
    vn_company_legal_name: Optional[str] = Field(default=None, max_length=300)
    vn_tax_code: Optional[str] = Field(default=None, max_length=20)
    vn_tax_address: Optional[str] = Field(default=None, max_length=500)
    # VAT rate is a fraction (0 ≤ rate ≤ 1). 0.10 = 10%, 0.08 = 8%, 0.05 = 5%.
    vn_vat_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    vn_invoice_email: Optional[str] = Field(default=None, max_length=320)


class OrgMemberCreateRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=200)
    user_email: Optional[str] = Field(default=None, max_length=320)
    role: Literal["admin", "analyst", "viewer"] = "viewer"


class OrgMemberInviteRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=320)
    role: Literal["admin", "analyst", "viewer"] = "viewer"


class OrgMemberInviteResponse(BaseModel):
    invite_id: str
    invited_at: str
    expires_at: str


class PendingInviteMember(BaseModel):
    user_email: str
    role: str


class PendingInviteDetail(BaseModel):
    org_id: str
    org_name: str
    industry: str
    plan: str
    role_offered: str
    invited_by: str
    invited_at: str
    expires_at: str
    members: list[PendingInviteMember] = Field(default_factory=list)


class PendingInviteAcceptRequest(BaseModel):
    org_id: str = Field(..., min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class PendingInviteAcceptResponse(BaseModel):
    org_id: str
    org_name: str
    role: str
    joined_at: str


class PendingInviteDeclineRequest(BaseModel):
    org_id: str = Field(..., min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class OrgDocumentRecord(BaseModel):
    doc_id: str
    title: str
    doc_type: str
    created_at: Optional[str] = None
    size: Optional[int] = None


class OrgDocumentUploadHint(BaseModel):
    type: Literal["structured_data_nudge"]
    message: str
    route: str
    source_kind: Literal["document"] = "document"
    rows: int = 0
    columns: int = 0
    numeric_ratio: float = 0.0
    sheet: str = ""


class OrgDocumentUploadResponse(BaseModel):
    doc_id: str
    title: str
    doc_type: str
    chunks: int
    conversion_status: str = ""   # "converted" | "skipped" | "failed" | ""
    conversion_warning: str = ""  # non-empty only when conversion_status != "converted"
    parser_used: str = ""
    page_count: int = 0
    sheet_count: int = 0
    slide_count: int = 0
    table_count: int = 0
    checksum: str = ""
    idempotent: bool = False
    duplicate_of_doc_id: str = ""
    warnings: list[str] = Field(default_factory=list)
    upload_hints: list[OrgDocumentUploadHint] = Field(default_factory=list)


class OrgDocumentFromUrlRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)


class OrgProfileUpdateRequest(BaseModel):
    org_name: Optional[str] = Field(default=None, max_length=200)
    industry: Optional[str] = Field(default=None, max_length=100)
    company_size: Optional[str] = Field(default=None, max_length=50)
    country: Optional[str] = Field(default=None, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=50)
    onboarding_completed: Optional[bool] = None


class BillingPrice(BaseModel):
    currency: Literal["USD", "VND"]
    cycle: Literal["monthly", "yearly"]
    amount: int
    price_id: Optional[str] = None


class BillingPlan(BaseModel):
    slug: str
    name: str
    monthly_query_limit: int
    seat_limit: int
    rag_doc_limit: int
    prices: list[BillingPrice] = Field(default_factory=list)


class BillingStatusResponse(BaseModel):
    trial_days: int
    stripe_publishable_key_present: bool
    stripe_secret_key_present: bool
    stripe_webhook_secret_present: bool
    stripe_sdk_present: bool = False
    configured_price_count: int
    catalog: list[BillingPlan] = Field(default_factory=list)


class BillingWebhookResponse(BaseModel):
    processed: bool
    event_type: str
    org_id: Optional[str] = None
    reason: Optional[str] = None
    applied: Optional[dict[str, Any]] = None


class BillingPlanSelectionRequest(BaseModel):
    plan: Literal["starter", "growth", "business"]
    currency: Literal["USD", "VND"] = "USD"
    cycle: Literal["monthly", "yearly"] = "monthly"
    start_trial: bool = True


class BillingPlanSelectionResponse(BaseModel):
    org: OrgSummaryResponse
    selected_price: BillingPrice
    trial_started: bool = True
    next_action: str
    notes: list[str] = Field(default_factory=list)


class BillingCheckoutSessionRequest(BaseModel):
    plan: Literal["starter", "growth", "business"]
    currency: Literal["USD", "VND"] = "USD"
    cycle: Literal["monthly", "yearly"] = "monthly"
    start_trial: bool = True
    success_url: Optional[str] = Field(default=None, max_length=1000)
    cancel_url: Optional[str] = Field(default=None, max_length=1000)


class BillingCheckoutSessionResponse(BaseModel):
    org: OrgSummaryResponse
    selected_price: BillingPrice
    mode: str
    session_id: str
    checkout_url: Optional[str] = None
    success_url: str
    cancel_url: str
    missing_config: list[str] = Field(default_factory=list)
    next_action: str
    preview_payload: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class BillingPortalSessionRequest(BaseModel):
    return_url: Optional[str] = Field(default=None, max_length=1000)


class BillingPortalSessionResponse(BaseModel):
    org_id: str
    mode: str
    portal_url: Optional[str] = None
    return_url: str
    missing_config: list[str] = Field(default_factory=list)
    next_action: str
    preview_payload: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class PrivacyMaskRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=20000)
    placeholder: Optional[str] = Field(default=None, max_length=50)


class PrivacyMaskResponse(BaseModel):
    original_text: str
    masked_text: str
    has_pii: bool
    spans: list[dict[str, Any]] = Field(default_factory=list)


class OrgDataExportResponse(BaseModel):
    org_id: str
    data_connector: str
    scope_model: str
    mask_pii: bool = False
    org: Optional[dict[str, Any]] = None
    members: list[dict[str, Any]] = Field(default_factory=list)
    scoped_tables: dict[str, Any] = Field(default_factory=dict)
    scoped_public_tables: dict[str, Any] = Field(default_factory=dict)
    tenant_schema_tables: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class OrgDeleteResponse(BaseModel):
    org_id: str
    data_connector: str
    deleted: bool
    deleted_counts: dict[str, int] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class TemplateMetricSummary(BaseModel):
    name: str
    label: str
    description: str = ""


class TemplateAssetSummary(BaseModel):
    schema_sql: bool = False
    data_contract: bool = False
    excel_template: Optional[str] = None


class TemplateCatalogEntry(BaseModel):
    slug: str
    name: str
    description: str = ""
    status: str
    metric_count: int
    starter_question_count: int
    sample_doc_count: int
    metrics: list[TemplateMetricSummary] = Field(default_factory=list)
    starter_questions: list[str] = Field(default_factory=list)
    sample_corpus_files: list[str] = Field(default_factory=list)
    landing: dict[str, str] = Field(default_factory=dict)
    assets: TemplateAssetSummary = Field(default_factory=TemplateAssetSummary)


class TemplateCatalogResponse(BaseModel):
    templates: list[TemplateCatalogEntry] = Field(default_factory=list)


class OrgTemplateApplyRequest(BaseModel):
    template_slug: str = Field(..., min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    bootstrap_sample_corpus: bool = False
    mode: str = Field(default="keep", pattern=r"^(fresh|keep)$")


class OrgTemplateApplyResponse(BaseModel):
    org: OrgSummaryResponse
    template: TemplateCatalogEntry
    bootstrap_applied: bool = False
    ingested_documents: int = 0
    notes: list[str] = Field(default_factory=list)


class OrgUsageLimits(BaseModel):
    monthly_query_limit: int
    seat_limit: int
    rag_doc_limit: int


class OrgUsageCounters(BaseModel):
    queries_this_month: int
    seats_used: int
    rag_docs_uploaded: int
    cache_hits_this_month: int
    estimated_cost_saved_usd: float


class OrgUsageUtilization(BaseModel):
    queries_ratio: float
    seats_ratio: float
    rag_docs_ratio: float


class OrgUsageResponse(BaseModel):
    org_id: str
    plan: str
    billing_status: Optional[str] = None
    trial_ends_at: Optional[str] = None
    limits: OrgUsageLimits
    usage: OrgUsageCounters
    utilization: OrgUsageUtilization
    near_limit_dimensions: list[str] = Field(default_factory=list)
    upgrade_recommended: bool = False
    notes: list[str] = Field(default_factory=list)


class DataImportPreviewTable(BaseModel):
    table_name: str
    row_count: int
    columns: list[str] = Field(default_factory=list)


class DataImportIssue(BaseModel):
    sheet: str
    row: Optional[int] = None
    column: Optional[str] = None
    code: str
    severity: Literal["block", "warn"]
    message_vi: str
    fix_vi: str


class DataImportInspectionSummary(BaseModel):
    block_count: int = 0
    warn_count: int = 0
    can_commit: bool = True
    committable_tables_count: int = 0
    skipped_tables_count: int = 0


class DataImportCandidateTargetTable(BaseModel):
    table_name: str
    confidence: float = 0.0


class DataImportCandidateTargetColumn(BaseModel):
    target_column: str
    label_vi: str = ""
    confidence: float = 0.0
    required: bool = False
    data_type: str = "text"


class DataImportColumnMapping(BaseModel):
    source_column: str
    target_column: Optional[str] = None
    confidence: float = 0.0
    transform_type: str = "text"
    required: bool = False
    decision_status: Literal["suggested", "needs_confirmation", "confirmed", "unresolved"] = "suggested"
    candidate_target_columns: list[DataImportCandidateTargetColumn] = Field(default_factory=list)


class DataImportSheetMapping(BaseModel):
    source_sheet: str
    target_table: Optional[str] = None
    confidence: float = 0.0
    header_row_index: int = 1
    row_count: int = 0
    sample_rows: list[dict[str, Any]] = Field(default_factory=list)
    source_headers: list[str] = Field(default_factory=list)
    column_mappings: list[DataImportColumnMapping] = Field(default_factory=list)
    ignored_columns: list[str] = Field(default_factory=list)
    issues: list[DataImportIssue] = Field(default_factory=list)
    candidate_target_tables: list[DataImportCandidateTargetTable] = Field(default_factory=list)


class DataImportFileMapping(BaseModel):
    file_name: str
    file_sha256: str
    file_size_bytes: int
    description: str = ""
    sheets: list[DataImportSheetMapping] = Field(default_factory=list)


class DataImportMappingPlan(BaseModel):
    plan_id: str = ""
    org_id: str = ""
    template_slug: str
    description: str = ""
    requires_mapping_confirmation: bool = False
    generated_at: str = ""
    prompt_version: str = ""
    mapping_source: str = ""  # "deterministic" | "ai" | "user_edited" (M0.2 typed provenance)
    files: list[DataImportFileMapping] = Field(default_factory=list)


class DataImportPreviewResponse(BaseModel):
    file_name: str
    file_size_bytes: int
    template_slug: str
    plan: str
    supported: bool
    table_summaries: list[DataImportPreviewTable] = Field(default_factory=list)
    missing_tables: list[str] = Field(default_factory=list)
    errors: list[DataImportIssue] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    ai_summary: Optional[str] = None
    predicted_dropped_rows: dict[str, int] = Field(default_factory=dict)
    summary: DataImportInspectionSummary = Field(default_factory=DataImportInspectionSummary)
    mapping_plan_id: Optional[str] = None
    mapping_plan: Optional[DataImportMappingPlan] = None
    requires_mapping_confirmation: bool = False
    requires_ai_mapping: bool = False
    ai_mapping_available: bool = False
    ai_mapping_locked_reason: Optional[str] = None
    ai_mapping_status: Optional[str] = None  # "applied" | "fallback" | "not_needed" | None (M0.2)
    suggested_action: str = "review"


class DataImportDroppedRowsItem(BaseModel):
    sheet: str
    fk_column: str
    target_table: str
    count: int


class DataImportSkippedTable(BaseModel):
    table: str
    reason: str  # "missing_required_columns" | "target_table_unresolved" | "duplicate_business_key" | ...
    missing_columns: list[str] = Field(default_factory=list)


class DataImportCommitResponse(BaseModel):
    org: OrgSummaryResponse
    batch_id: str
    file_name: str
    file_size_bytes: int
    template_slug: str
    imported_tables: dict[str, int] = Field(default_factory=dict)
    skipped_tables: list[DataImportSkippedTable] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    activated: bool = False
    notes: list[str] = Field(default_factory=list)
    dropped_rows: list[DataImportDroppedRowsItem] = Field(default_factory=list)
    dropped_total: int = 0
    mapping_plan_id: Optional[str] = None
    data_health_status: Literal["pending", "saved", "failed", "skipped"] = "skipped"
    data_health_artifact_id: Optional[str] = None


class OrgMetricDefinition(BaseModel):
    name: str
    label: str
    description: str = ""
    formula_expression: str = ""
    grain: str = ""
    owner: str = ""
    tags: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    overridden: bool = False


class OrgColumnDefinition(BaseModel):
    table_name: str
    table_label: str = ""
    table_description: str = ""
    column_name: str
    label: str
    description: str = ""
    dtype: str = ""
    required: bool = True
    overridden: bool = False


class OrgDefinitionsResponse(BaseModel):
    org_id: str
    template_slug: str
    metrics: list[OrgMetricDefinition] = Field(default_factory=list)
    columns: list[OrgColumnDefinition] = Field(default_factory=list)
    metric_override_count: int = 0
    column_override_count: int = 0
    updated_at: Optional[str] = None
    override_file: Optional[str] = None
    notes: list[str] = Field(default_factory=list)


class OrgMetricDefinitionUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    label: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = Field(default=None, max_length=4000)
    formula_expression: Optional[str] = Field(default=None, max_length=4000)
    grain: Optional[str] = Field(default=None, max_length=50)
    owner: Optional[str] = Field(default=None, max_length=200)
    tags: Optional[list[str]] = None
    aliases: Optional[list[str]] = None
    clear_override: bool = False


class OrgColumnDefinitionUpdate(BaseModel):
    table_name: str = Field(..., min_length=1, max_length=120)
    column_name: str = Field(..., min_length=1, max_length=120)
    label: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = Field(default=None, max_length=4000)
    clear_override: bool = False


class OrgDefinitionsUpdateRequest(BaseModel):
    metrics: list[OrgMetricDefinitionUpdate] = Field(default_factory=list)
    columns: list[OrgColumnDefinitionUpdate] = Field(default_factory=list)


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


class DefinitionsAutoSuggestRequest(BaseModel):
    table_name: str
    column_name: str
    sample_values: list[str] = Field(default_factory=list)


class DefinitionsAutoSuggestResponse(BaseModel):
    table_name: str
    column_name: str
    suggested_description: str
    model: str = "gpt-5.4-nano-2026-03-17"
    rate_limited: bool = False


# C4.1 — Semantic override schemas

class SemanticOverrideVersionSummary(BaseModel):
    version: int
    template: str
    updated_at: str
    updated_by: str = ""


class SemanticOverrideResponse(BaseModel):
    org_id: str
    override_yaml: str
    version: Optional[int] = None
    history: list[SemanticOverrideVersionSummary] = Field(default_factory=list)


class SemanticOverrideSaveRequest(BaseModel):
    override_yaml: str = Field(..., description="YAML string matching metrics.yml partial override format")
    template: str = Field(default="heavy_industry")
    updated_by: str = Field(default="")


# ---------------------------------------------------------------------------
# Query Decomposition (multi-hop reasoning)
# ---------------------------------------------------------------------------


class SubQueryStep(BaseModel):
    """A single atomic step in a decomposition plan."""
    step_id: str                                    # "step_1", "step_2", ...
    description: str                                # Vietnamese: what this step computes
    question_rewrite: str                           # Atomic Vietnamese question for this step
    target_entity_type: str = "generic"             # "project", "customer", etc.
    target_tables: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)  # step_ids this depends on
    join_key: Optional[str] = None                  # Field to join with dependent results
    expected_columns: list[str] = Field(default_factory=list)


class DecompositionPlan(BaseModel):
    """The full multi-hop execution plan."""
    is_multi_hop: bool = False
    confidence: float = 0.0
    hop_count: int = 1
    rationale: str = ""
    steps: list[SubQueryStep] = Field(default_factory=list)
    composition_strategy: Literal["join", "union", "enrich", "filter_chain"] = "join"
    fallback_to_single_hop: bool = False
    fallback_reason: Optional[str] = None


class SubQueryResult(BaseModel):
    """Result from executing one sub-query step."""
    step_id: str
    status: Literal["success", "failed", "timeout", "skipped"] = "skipped"
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    sql: Optional[str] = None
    error: Optional[str] = None
    latency_ms: int = 0
    tables_used: list[str] = Field(default_factory=list)


class DecompositionMetrics(BaseModel):
    """Observability metrics for decomposition."""
    is_multi_hop: bool = False
    hop_count: int = 1
    decomposition_confidence: float = 0.0
    decomposition_latency_ms: int = 0
    step_latencies_ms: dict[str, int] = Field(default_factory=dict)
    composition_strategy: str = ""
    fallback_used: bool = False
    fallback_reason: str = ""


# ---------------------------------------------------------------------------
# C2 (Phase 2) — Chart drill-down schemas
# ---------------------------------------------------------------------------


class ChartDrillRequest(BaseModel):
    """Request to drill down from a chart click or brush selection.

    The drill goes through the full pipeline (same allowlist, column validator,
    AST guard, LIMIT clamp) — never slices already-returned rows client-side.
    """
    # Originating query context
    parent_query_id: str = Field(..., min_length=1, max_length=100)
    parent_question: str = Field(..., min_length=1, max_length=500)
    session_id: str = Field(..., min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    parent_dataset_version: Optional[str] = Field(default=None, max_length=500)

    # Drill target: the clicked dimension value (bar/segment) or date range (brush)
    dimension: str = Field(..., min_length=1, max_length=100,
                           description="Dimension field being drilled (e.g. 'business_unit', 'month')")
    value: Optional[str] = Field(
        default=None, max_length=500,
        description="Clicked dimension value for point-drill (e.g. 'Offshore', '2024-03')",
    )
    # Brush/zoom: date range (ISO date strings)
    date_from: Optional[str] = Field(default=None, max_length=20)
    date_to: Optional[str] = Field(default=None, max_length=20)

    # Optional finer grain to drill into (e.g. month → week, BU → project)
    target_grain: Optional[str] = Field(default=None, max_length=50)

    persona_id: Optional[str] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

    # Parent chart metric context — used to keep the drill label consistent with
    # the clicked chart (e.g. oee brush drill must not re-label as doanh thu).
    parent_metric: Optional[str] = Field(default=None, max_length=100)
    parent_metric_label: Optional[str] = Field(default=None, max_length=200)


class ChartDrillLineage(BaseModel):
    parent_query_id: str
    drill_dimension: str
    drill_value: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    target_grain: Optional[str] = None
    artifact_id: Optional[str] = None


class ChartDrillResponse(BaseModel):
    """Result of a chart drill query.  Mirrors QueryResponse for result fields
    but adds lineage and drill metadata so ExplainPanel can show the chain."""
    query_id: str = ""
    drill_question: str          # The synthesised question sent to the pipeline
    sql: str
    columns: list[str]
    column_labels: dict[str, str] = Field(default_factory=dict)
    rows: list[dict[str, Any]]
    charts: list[ChartConfig] = Field(default_factory=list)
    # Per-column unit/format authority so the drill modal's ChartView formats
    # OEE/ratio/currency correctly instead of falling back to name-regex heuristics.
    unit_metadata: dict[str, MetricUnit] = Field(default_factory=dict)
    insight: Optional[Any] = None   # InsightResponse shape, relaxed for now
    latency_ms: int = 0
    lineage: ChartDrillLineage
    # Trust metadata (T2)
    abstained: bool = False
    abstain_message: Optional[str] = None
    self_verify_passed: Optional[bool] = None
    ast_enforced: bool = False
    cached: bool = False
    # Echoed back from the request so the modal can label correctly even when
    # the drill re-query returns different column names than the parent chart.
    parent_metric: Optional[str] = None
    parent_metric_label: Optional[str] = None


# --- Mechanical dashboard (A) — curated, deterministic, honest-state KPI surface ---

class DataIssueRecord(BaseModel):
    id: str
    title: str
    severity: Literal["critical", "high", "medium", "low"]
    scope: dict[str, Any] = Field(default_factory=dict)
    impacted: dict[str, Any] = Field(default_factory=dict)
    sample_values: list[str] = Field(default_factory=list)
    affected_kpis: list[str] = Field(default_factory=list)
    business_impact: Optional[str] = None
    likely_cause: str = ""
    remediation_steps: list[str] = Field(default_factory=list)
    actions: list[dict[str, Any]] = Field(default_factory=list)
    owner: Optional[str] = None
    status: Literal["open", "resolved", "accepted"] = "open"
    source_batch_id: Optional[str] = None
    created_at: str
    resolved_at: Optional[str] = None
    evidence: list[dict[str, Any]] = Field(default_factory=list)


class DashboardDrillContext(BaseModel):
    metric: str
    filters: dict[str, Any] = Field(default_factory=dict)
    period: dict[str, Any] = Field(default_factory=dict)
    entity: dict[str, Any] = Field(default_factory=dict)


class DashboardMetricCard(BaseModel):
    metric_id: str
    label: str
    value: Optional[float] = None
    unit_metadata: Optional[MetricUnit] = None
    comparison_period: Optional[str] = None
    change_abs: Optional[float] = None
    change_pct: Optional[float] = None
    freshness_ts: Optional[str] = None
    investigation_supported: bool = True
    drill_context: DashboardDrillContext
    state: Literal["ok", "partial", "locked"] = "locked"
    state_note: Optional[str] = None
    ask_orca_question: str = ""


class DashboardChartPanel(BaseModel):
    chart_id: str
    title: str
    description: str = ""
    state: Literal["ok", "partial", "locked"] = "locked"
    state_note: Optional[str] = None
    freshness_ts: Optional[str] = None
    columns: list[str] = Field(default_factory=list)
    column_labels: dict[str, str] = Field(default_factory=dict)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    charts: list[ChartConfig] = Field(default_factory=list)
    unit_metadata: dict[str, MetricUnit] = Field(default_factory=dict)
    drill_context: DashboardDrillContext
    ask_orca_question: str = ""


class OrgDashboardResponse(BaseModel):
    org_id: str
    template: str
    supported: bool = True
    checked_at: str
    freshness_ts: Optional[str] = None
    data_issue_count: int = 0
    issues: list[DataIssueRecord] = Field(default_factory=list)
    cards: list[DashboardMetricCard] = Field(default_factory=list)
    charts: list[DashboardChartPanel] = Field(default_factory=list)
    ai_summary: Optional[str] = None
    ai_summary_source: Literal["ai", "deterministic"] = "deterministic"
    note: Optional[str] = None
