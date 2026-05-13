export interface EntityResolution {
  raw_input: string;
  canonical: string;
  entity_type: "project" | "contract" | "customer" | "asset";
  confidence: number;
  resolution_method: "alias" | "fuzzy" | "exact";
}

export interface ActionItem {
  title: string;
  type: "task" | "alert" | "report";
  priority: "high" | "medium" | "low";
  target_id?: string;
}

export interface InsightResponse {
  summary: string;
  trends: string[];
  anomalies: string[];
  causes: string[];
  actions: ActionItem[];
  confidence: number;
  data_sources: string[];
}

export interface ChartConfig {
  type: "line" | "bar" | "pie" | "combo" | "area";
  x_key: string;
  y_keys: string[];
  title: string;
  description: string;
  colors: string[];
}

export interface RequestIntentDecision {
  request_intent: "analytics_query" | "greeting_or_help" | "out_of_scope";
  confidence: number;
  reason: string;
  blocked: boolean;
  suggested_questions: string[];
}

export interface MetricUnit {
  family: "currency_vnd" | "ratio" | "percentage" | "count" | "identifier" | "text";
  raw_value?: number | null;
  raw_text?: string | null;
  display_value: string;
  raw_display_value: string;
  unit: string;
  scale: number;
  precision: number;
  already_scaled?: boolean;
}

export interface QueryPlan {
  intent: "customer" | "project" | "contract" | "generic";
  query_mode: "ranking" | "comparison" | "trend" | "risk" | "breakdown" | "generic";
  strategy: "deterministic" | "llm";
  complexity: "low" | "medium" | "hard";
  dimensions: string[];
  kpis: string[];
  time_grain: "month" | "quarter" | "year" | "none";
  limit: number;
  hard_reasoning: boolean;
  rationale: string;
}

export interface StageMetric {
  stage: string;
  latency_ms: number;
  input_tokens: number;
  cached_input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
  llm_calls: number;
  models: string[];
}

export interface ObservabilitySummary {
  trace_id: string;
  total_latency_ms: number;
  input_tokens: number;
  cached_input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
  stage_metrics: StageMetric[];
}

export interface EvalCaseResult {
  question: string;
  passed: boolean;
  score: number;
  checks: Record<string, boolean>;
  detail?: string;
  latency_ms: number;
}

export interface EvalSuiteResult {
  name: string;
  total: number;
  passed: number;
  pass_rate: number;
  cases: EvalCaseResult[];
}

export interface EvalRunResult {
  ts: string;
  overall_pass_rate: number;
  golden: EvalSuiteResult;
  sql_correctness: EvalSuiteResult;
}

export interface QueryLogEntry {
  ts: string;
  question: string;
  question_hash: string;
  session_hash: string;
  tables_used: string[];
  latency_ms: number;
  cached: boolean;
  query_mode?: string;
  observability?: ObservabilitySummary;
}

export interface ScopeDebug {
  source_entity_type?: string;
  source_entity_set_id?: string;
  source_key_field?: string;
  source_values_count: number;
  source_values_preview: string[];
  target_entity_type?: string;
  operation?: string;
}

export interface ScopeSnapshotDebug {
  entity_type?: string;
  entity_set_id?: string;
  key_field?: string;
  value_field?: string;
  count: number;
  preview: string[];
}

export interface LineageDebug {
  source_turn_id?: string;
  relationship_path: string[];
  must_preserve_source_columns: string[];
}

export interface FilterAppliedDebug {
  applied: boolean;
  filter_field?: string;
  value_count: number;
  sql_contains_filter_field: boolean;
}

export interface FilterAppliedItemDebug {
  scope_role?: string;
  filter_field?: string;
  value_count: number;
  sql_contains_filter_field: boolean;
  applied: boolean;
}

export interface AmbiguityDebug {
  is_ambiguous: boolean;
  requires_clarification: boolean;
  confidence: number;
  confidence_gap: number;
  reason: string;
  candidates: Array<Record<string, any>>;
}

export interface QueryDebugMetadata {
  answer_scope: ScopeDebug;
  source_scope: ScopeSnapshotDebug;
  anchor_scope: ScopeSnapshotDebug;
  lineage: LineageDebug;
  filter_applied: FilterAppliedDebug;
  filters_applied: FilterAppliedItemDebug[];
  ambiguity?: AmbiguityDebug;
}

export interface LogsSummary {
  total_queries: number;
  avg_latency_ms: number;
  p50_latency_ms?: number;
  p95_latency_ms?: number;
  avg_tokens: number;
  avg_cost_usd: number;
  cache_hit_ratio: number;
  llm_query_ratio?: number;
  top_failure_patterns?: Array<{ pattern: string; count: number }>;
  feedback_total?: number;
  feedback_positive?: number;
  feedback_negative?: number;
  feedback_positive_rate?: number;
  // P1/D2 cost rollup (sourced from audit_log, served by /api/logs).
  cost_total_usd_today?: number;
  cost_total_usd_7d?: number;
  cost_per_query_today?: number;
  cost_by_tier_today?: Record<string, number>;
  cost_by_tier_7d?: Record<string, number>;
  decision_mode_counts?: Record<string, number>;
  cache_layer_counts?: Record<string, number>;
}

export interface DecisionLayerMetadata {
  mode: "auto" | "auto_with_explain" | "clarification";
  confidence: number;
  explanation: string;
  options: string[];
}

export interface LogsResponse {
  items: QueryLogEntry[];
  summary: LogsSummary;
  latest_eval?: EvalRunResult;
}

export interface QueryResponse {
  query_id?: string;
  question: string;
  sql?: string;
  columns: string[];
  column_labels?: Record<string, string>;
  rows: Record<string, any>[];
  charts: ChartConfig[];
  chart_config?: ChartConfig;
  insight: InsightResponse;
  entity_resolutions?: EntityResolution[];
  cached: boolean;
  latency_ms: number;
  query_mode?: string;
  planner?: QueryPlan;
  observability?: ObservabilitySummary;
  debug_metadata?: QueryDebugMetadata;
  request_intent?: RequestIntentDecision;
  direct_response?: string;
  unit_metadata?: Record<string, MetricUnit>;
  user_id?: string;
  user_role?: string;
  rbac_filters_applied?: Array<Record<string, any>>;
  decision?: DecisionLayerMetadata;
  rag_hits?: RagSearchHit[];
  response_type?: "analytics" | "rag" | "direct";
}

export interface RagSearchHit {
  doc_id: string;
  chunk_id: string;
  title: string;
  doc_type: string;
  source_path: string;
  doc_date?: string | null;
  page?: number | null;
  section?: string;
  content: string;
  score: number;
  text_score?: number;
  citation: string;
}

export type FeedbackRating = "up" | "down";

export type QueryStreamEvent =
  | { event: "request_intent"; data: { request_intent: RequestIntentDecision } }
  | { event: "message"; data: { message: string } }
  | { event: "table"; data: Partial<QueryResponse> }
  | { event: "insight"; data: { insight: InsightResponse } }
  | { event: "charts"; data: { charts: ChartConfig[]; chart_config?: ChartConfig } }
  | { event: "done"; data: { response: QueryResponse } }
  | { event: "error"; data: { status_code?: number; detail: string; options?: Array<{ id: string; label: string; entity_type?: string; confidence?: number }> } };

export interface ClarifyOption {
  id: string;
  label: string;
  entity_type?: string;
}

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  isLoading?: boolean;
  data?: QueryResponse;
  error?: string;
  clarifyOptions?: ClarifyOption[];
  requestText?: string;
  createdAt: string;
}

export interface ChatSessionSummary {
  id: string;
  title: string;
  first_question?: string | null;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface ChatSessionDetail extends ChatSessionSummary {
  messages: Message[];
}
