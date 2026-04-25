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

export interface LogsSummary {
  total_queries: number;
  avg_latency_ms: number;
  avg_tokens: number;
  avg_cost_usd: number;
  cache_hit_ratio: number;
}

export interface LogsResponse {
  items: QueryLogEntry[];
  summary: LogsSummary;
  latest_eval?: EvalRunResult;
}

export interface QueryResponse {
  question: string;
  sql: string;
  columns: string[];
  column_labels: Record<string, string>;
  rows: Record<string, any>[];
  charts: ChartConfig[];
  chart_config?: ChartConfig;
  insight: InsightResponse;
  entity_resolutions: EntityResolution[];
  cached: boolean;
  latency_ms: number;
  query_mode?: string;
  planner?: QueryPlan;
  observability?: ObservabilitySummary;
}

export type QueryStreamEvent =
  | { event: "table"; data: Partial<QueryResponse> }
  | { event: "insight"; data: { insight: InsightResponse } }
  | { event: "charts"; data: { charts: ChartConfig[]; chart_config?: ChartConfig } }
  | { event: "done"; data: { response: QueryResponse } }
  | { event: "error"; data: { status_code?: number; detail: string } };

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  isLoading?: boolean;
  data?: QueryResponse;
  error?: string;
  requestText?: string;
}
