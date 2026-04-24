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

export interface QueryResponse {
  question: string;
  sql: string;
  columns: string[];
  rows: Record<string, any>[];
  charts: ChartConfig[];
  chart_config?: ChartConfig;
  insight: InsightResponse;
  entity_resolutions: EntityResolution[];
  cached: boolean;
  latency_ms: number;
}

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  isLoading?: boolean;
  data?: QueryResponse;
  error?: string;
  requestText?: string;
}
