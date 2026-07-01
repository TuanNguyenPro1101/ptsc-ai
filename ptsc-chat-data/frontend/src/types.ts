export interface EntityResolution {
  raw_input: string;
  canonical: string;
  entity_type: "project" | "contract" | "customer" | "asset";
  confidence: number;
  resolution_method: "alias" | "fuzzy" | "exact" | "org_memory_alias";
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
  /** C2 (Phase 2): drill-down support. drillable=true → clicking a bar/segment
   *  triggers a new guarded pipeline query at finer grain. */
  drillable?: boolean;
  /** The dimension field to drill on (e.g. "business_unit", "month"). Defaults to x_key. */
  drill_dim?: string | null;
  /** C2 (Phase 2): time-series brush. brushable=true → selecting a range on a
   *  line/area chart re-queries that window through the pipeline. */
  brushable?: boolean;
}

/** C2 (Phase 2): drill request payload */
export interface ChartDrillRequest {
  parent_query_id: string;
  parent_question: string;
  session_id: string;
  dimension: string;
  value?: string | null;
  date_from?: string | null;
  date_to?: string | null;
  target_grain?: string | null;
  persona_id?: string | null;
  /** Parent chart metric key (e.g. "oee") — keeps drill label consistent with the clicked chart. */
  parent_metric?: string | null;
  /** Human-readable Vietnamese label for parent_metric (e.g. "OEE (hiệu suất thiết bị)"). */
  parent_metric_label?: string | null;
}

/** C2 (Phase 2): drill response from /api/query/drill */
export interface ChartDrillResponse {
  query_id: string;
  drill_question: string;
  sql: string;
  columns: string[];
  column_labels: Record<string, string>;
  rows: Record<string, unknown>[];
  charts: ChartConfig[];
  /** Per-column unit/format authority so ChartView formats OEE/ratio/currency
   * correctly in the drill modal (parity with the main result panel). */
  unit_metadata?: Record<string, MetricUnit>;
  insight: unknown | null;
  latency_ms: number;
  lineage: {
    parent_query_id: string;
    drill_dimension: string;
    drill_value?: string | null;
    date_from?: string | null;
    date_to?: string | null;
    target_grain?: string | null;
    artifact_id?: string | null;
  };
  abstained: boolean;
  abstain_message?: string | null;
  self_verify_passed?: boolean | null;
  ast_enforced: boolean;
  cached: boolean;
  parent_metric?: string | null;
  parent_metric_label?: string | null;
}

export interface RequestIntentDecision {
  request_intent: "analytics_query" | "document_lookup" | "mixed_sql_rag_unsupported" | "web_company_fusion" | "greeting_or_help" | "out_of_scope";
  confidence: number;
  reason: string;
  blocked: boolean;
  suggested_questions: string[];
  secondary_intent?: string | null;
  hybrid_mode?: boolean;
}

export type WebSearchMode = "auto" | "off";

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

export interface DecisionLayerMetadata {
  mode: "auto" | "auto_with_explain" | "clarification";
  confidence: number;
  explanation: string;
  options: string[];
}

export interface EvidenceSource {
  type: "table" | "document" | "view";
  name: string;
  role?: string;
  semantic_version?: string;
}

export interface EvidencePackage {
  sources: EvidenceSource[];
  sql_lineage?: string | null;
  rag_chunks?: Array<{ doc_id: string; score: number; source_url?: string }> | null;
  confidence: number;
  reproducibility_token: string;
  policy_status: {
    pii_masked: boolean;
    rbac_role: string;
    allowed_tables: string[];
    cache_layer: string;
  };
  cache_key_version: string;
  generated_at: string;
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
  external_sources?: ExternalSourceHit[];
  response_type?: "analytics" | "rag" | "direct" | "web_fusion";
  web_search_status?: "enabled" | "off" | "locked" | "failed" | null;
  web_search_notice?: string | null;
  evidence?: EvidencePackage;
}

export interface ExternalSourceHit {
  title: string;
  url: string;
  domain: string;
  excerpt?: string;
  confidence?: number;
  published_at?: string | null;
  source_type?: "web";
}

export interface RagSearchHit {
  doc_id: string;
  chunk_id: string;
  title: string;
  doc_type: string;
  source_kind?: "sql" | "document";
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
  | { event: "rag_sources"; data: Partial<QueryResponse> }
  | { event: "web_sources"; data: Partial<QueryResponse> }
  | { event: "table"; data: Partial<QueryResponse> }
  | { event: "insight"; data: { insight: InsightResponse } }
  | { event: "insight_summary_delta"; data: { delta: string } }
  | { event: "charts"; data: { charts: ChartConfig[]; chart_config?: ChartConfig } }
  | { event: "done"; data: { response: QueryResponse } }
  | { event: "error"; data: { status_code?: number; detail: string; options?: Array<{ id: string; label: string; entity_type?: string; confidence?: number }> } };

export interface ClarifyOption {
  id: string;
  label: string;
  entity_type?: string;
  preview?: string[];
}

export type StreamStage = "planning" | "sql" | "insight" | "charts" | "done";

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  isLoading?: boolean;
  data?: QueryResponse;
  error?: string;
  clarifyOptions?: ClarifyOption[];
  requestText?: string;
  webSearchMode?: WebSearchMode;
  createdAt: string;
  /** Pipeline stage derived from the live stream events (not parsed from content). */
  stage?: StreamStage;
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

export interface TemplateMetricSummary {
  name: string;
  label: string;
  description: string;
}

export interface TemplateAssetSummary {
  schema_sql: boolean;
  data_contract: boolean;
  excel_template?: string | null;
}

export interface TemplateCatalogEntry {
  slug: string;
  name: string;
  description: string;
  status: string;
  metric_count: number;
  starter_question_count: number;
  sample_doc_count: number;
  metrics: TemplateMetricSummary[];
  starter_questions: string[];
  sample_corpus_files: string[];
  landing: Record<string, string>;
  assets: TemplateAssetSummary;
}

export interface TemplateCatalogResponse {
  templates: TemplateCatalogEntry[];
}

export interface OrgSummaryResponse {
  org_id: string;
  org_name: string;
  industry: string;
  role?: string | null;
  is_pre_invited?: boolean | null;
  company_size?: string | null;
  country?: string | null;
  phone?: string | null;
  onboarding_completed_at?: string | null;
  setup_step?: string | null;
  setup_template?: string | null;
  setup_updated_at?: string | null;
  active_import_batch_id?: string | null;
  active_sqlite_db_path?: string | null;
  active_import_source_path?: string | null;
  active_imported_at?: string | null;
  plan: string;
  billing_status?: string | null;
  billing_currency?: string | null;
  stripe_customer_id?: string | null;
  stripe_subscription_id?: string | null;
  billing_email?: string | null;
  plan_updated_at?: string | null;
  trial_started_at?: string | null;
  trial_ends_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  discount_code?: string | null;
  discount_applied_at?: string | null;
  pilot_expires_at?: string | null;
  payment_method_added_at?: string | null;
  trial_query_count?: number;
  // Activation key model (Task B)
  activation_key?: string | null;
  tier?: string | null;
  seat_limit?: number | null;
  activated_at?: string | null;
  vn_company_legal_name?: string | null;
  vn_tax_code?: string | null;
  vn_tax_address?: string | null;
  vn_vat_rate?: number | null;
  vn_invoice_email?: string | null;
  audit_retention_days?: number | null;
}

export interface OrgFeatureSettingState {
  feature_key: "web_search" | "ai_excel_import";
  allowed: boolean;
  enabled: boolean;
  locked_reason?: string | null;
  required_tiers: string[];
  org_tier: string;
  updated_at?: string | null;
  updated_by?: string | null;
}

export interface OrgFeatureSettingsResponse {
  org_id: string;
  web_search: OrgFeatureSettingState;
  ai_excel_import: OrgFeatureSettingState;
}

export interface OrgActivationResponse {
  org_id: string;
  tier: string;
  seat_limit: number;
  plan: string;
  activated_at: string;
  features: string[];
}

export interface VnTaxUpdateRequest {
  vn_company_legal_name?: string | null;
  vn_tax_code?: string | null;
  vn_tax_address?: string | null;
  vn_vat_rate?: number | null;
  vn_invoice_email?: string | null;
}

export interface OrgUsageLimits {
  monthly_query_limit: number;
  seat_limit: number;
  rag_doc_limit: number;
}

export interface OrgUsageCounters {
  queries_this_month: number;
  seats_used: number;
  rag_docs_uploaded: number;
  cache_hits_this_month: number;
  estimated_cost_saved_usd: number;
}

export interface OrgUsageUtilization {
  queries_ratio: number;
  seats_ratio: number;
  rag_docs_ratio: number;
}

export interface OrgUsageResponse {
  org_id: string;
  plan: string;
  billing_status?: string | null;
  trial_ends_at?: string | null;
  limits: OrgUsageLimits;
  usage: OrgUsageCounters;
  utilization: OrgUsageUtilization;
  near_limit_dimensions: string[];
  upgrade_recommended: boolean;
  notes: string[];
}

export interface OrgMemberRecord {
  org_id: string;
  user_id: string;
  user_email?: string | null;
  role: string;
  invited_by?: string | null;
  invited_at?: string | null;
  invite_pending?: boolean;
  joined_at: string;
  welcome_email_sent_at?: string | null;
}

export interface OrgMemberInviteResponse {
  invite_id: string;
  invited_at: string;
  expires_at: string;
}

export interface PendingInviteMember {
  user_email: string;
  role: string;
}

export interface PendingInviteDetail {
  org_id: string;
  org_name: string;
  industry: string;
  plan: string;
  role_offered: string;
  invited_by: string;
  invited_at: string;
  expires_at: string;
  members: PendingInviteMember[];
}

export interface PendingInviteAcceptResponse {
  org_id: string;
  org_name: string;
  role: string;
  joined_at: string;
}

export interface BriefingSchedule {
  id: number;
  org_id: string;
  owner_user_id: string;
  name: string;
  frequency: string;
  send_time: string;
  timezone: string;
  enabled: boolean;
  kpi_set: string[];
  sections: Record<string, boolean>;
  recipients: string[];
  created_by?: string | null;
  created_at: string;
  updated_at: string;
}

export interface BriefingHistoryItem {
  run_id: number;
  briefing_id: number;
  scheduled_at: string;
  generated_at?: string | null;
  status: string;
  error?: string | null;
  delivery_count: number;
  owner_user_id: string;
  name: string;
  recipient_email?: string | null;
  recipient_user_id?: string | null;
  delivery_status?: string | null;
  provider_message_id?: string | null;
  delivered_at?: string | null;
}

export interface BriefingListResponse {
  items: BriefingSchedule[];
  history: BriefingHistoryItem[];
  org_tier: string;
  flag_enabled: boolean;
}

export interface OrgReadinessResponse {
  is_ready: boolean;
  template_applied: boolean;
  has_data: boolean;
  missing_steps: string[];
  checked_at: string;
}

export interface OrgSetupStateResponse {
  org_id: string;
  setup_step: string;
  setup_template?: string | null;
  setup_updated_at?: string | null;
  onboarding_completed_at?: string | null;
}

export interface DataImportPreviewTable {
  table_name: string;
  row_count: number;
  columns: string[];
}

export interface DataImportIssue {
  sheet: string;
  row?: number | null;
  column?: string | null;
  code: string;
  severity: 'block' | 'warn';
  message_vi: string;
  fix_vi: string;
}

export interface DataImportInspectionSummary {
  block_count: number;
  warn_count: number;
  can_commit: boolean;
  // Only the AI-mapper preview path (excel_schema_import) emits these; the
  // deterministic import_inspector path omits them. Optional + guarded reads.
  committable_tables_count?: number;
  skipped_tables_count?: number;
}

export interface DataImportCandidateTargetTable {
  table_name: string;
  confidence: number;
}

export interface DataImportCandidateTargetColumn {
  target_column: string;
  label_vi: string;
  confidence: number;
  required: boolean;
  data_type: string;
}

export interface DataImportColumnMapping {
  source_column: string;
  target_column?: string | null;
  confidence: number;
  transform_type: string;
  required: boolean;
  decision_status: 'suggested' | 'needs_confirmation' | 'confirmed' | 'unresolved';
  candidate_target_columns: DataImportCandidateTargetColumn[];
}

export interface DataImportSheetMapping {
  source_sheet: string;
  target_table?: string | null;
  confidence: number;
  header_row_index: number;
  row_count: number;
  sample_rows: Record<string, any>[];
  source_headers: string[];
  column_mappings: DataImportColumnMapping[];
  ignored_columns: string[];
  issues: DataImportIssue[];
  candidate_target_tables: DataImportCandidateTargetTable[];
}

export interface DataImportFileMapping {
  file_name: string;
  file_sha256: string;
  file_size_bytes: number;
  description: string;
  sheets: DataImportSheetMapping[];
}

export interface DataImportMappingPlan {
  plan_id: string;
  org_id: string;
  template_slug: string;
  description: string;
  requires_mapping_confirmation: boolean;
  generated_at: string;
  prompt_version: string;
  /** Typed provenance (M0.2): "deterministic" | "ai" | "user_edited". Replaces brittle
   * prompt_version substring matching when deciding whether to feed a plan back to the AI. */
  mapping_source?: string;
  files: DataImportFileMapping[];
}

export interface DataImportPreviewResponse {
  file_name: string;
  file_size_bytes: number;
  template_slug: string;
  plan: string;
  supported: boolean;
  table_summaries: DataImportPreviewTable[];
  missing_tables: string[];
  errors: DataImportIssue[];
  notes: string[];
  ai_summary?: string | null;
  predicted_dropped_rows: Record<string, number>;
  summary: DataImportInspectionSummary;
  mapping_plan_id?: string | null;
  mapping_plan?: DataImportMappingPlan | null;
  requires_mapping_confirmation?: boolean;
  requires_ai_mapping?: boolean;
  ai_mapping_available?: boolean;
  ai_mapping_locked_reason?: string | null;
  /** Honest AI status (M0.2): "applied" | "fallback" | "not_needed" | null. "fallback" means
   * AI was needed but failed/timed-out and a deterministic mapping is shown instead. */
  ai_mapping_status?: string | null;
  suggested_action?: string;
}

export interface DataImportDroppedRowsItem {
  sheet: string;
  fk_column: string;
  target_table: string;
  /** A few distinct unresolved FK values so the wizard can name the offending
   * codes (e.g. machine_code "CNC-07") instead of only showing a count. */
  sample_values?: string[];
  count: number;
}

export interface DataImportCommitResponse {
  org: OrgSummaryResponse;
  batch_id: string;
  file_name: string;
  file_size_bytes: number;
  template_slug: string;
  imported_tables: Record<string, number>;
  skipped_tables?: Array<{ table: string; reason: string; missing_columns: string[] }>;
  warnings: string[];
  activated: boolean;
  notes: string[];
  dropped_rows: DataImportDroppedRowsItem[];
  dropped_total: number;
  mapping_plan_id?: string | null;
  data_health_status?: 'pending' | 'saved' | 'failed' | 'skipped';
  data_health_artifact_id?: string | null;
}

export interface DataCoverageQuestion {
  id: string;
  text: string;
  status: 'answerable' | 'locked';
  needs_tables: string[];
  needs_tables_labels?: string[];  // human-readable Vietnamese labels (no technical names shown to user)
}

export interface DataCoverageTableCoverage {
  populated: boolean;
  effectively_populated: boolean;
  null_required_columns: string[];
}

export interface DataCoverageResponse {
  tables: Record<string, boolean>;
  tables_coverage?: Record<string, DataCoverageTableCoverage>;
  questions: DataCoverageQuestion[];
}

export interface DataImportSkippedTable {
  table: string;
  reason: string;
  missing_columns: string[];
}

export interface OrgDocumentRecord {
  doc_id: string;
  title: string;
  doc_type: string;
  created_at: string | null;
  size: number | null;
}

export interface OrgDocumentUploadHint {
  type: 'structured_data_nudge';
  message: string;
  route: string;
  source_kind: 'document';
  rows?: number;
  columns?: number;
  numeric_ratio?: number;
  sheet?: string;
}

export interface OrgDocumentUploadResponse {
  doc_id: string;
  title: string;
  doc_type: string;
  chunks: number;
  conversion_status?: string;   // "converted" | "skipped" | "failed" | ""
  conversion_warning?: string;
  upload_hints?: OrgDocumentUploadHint[];
}

export interface OrgMetricDefinition {
  name: string;
  label: string;
  description: string;
  formula_expression: string;
  grain: string;
  owner: string;
  tags: string[];
  aliases: string[];
  overridden: boolean;
}

export interface OrgColumnDefinition {
  table_name: string;
  table_label: string;
  table_description: string;
  column_name: string;
  label: string;
  description: string;
  dtype: string;
  required: boolean;
  overridden: boolean;
}

export interface OrgDefinitionsResponse {
  org_id: string;
  template_slug: string;
  metrics: OrgMetricDefinition[];
  columns: OrgColumnDefinition[];
  metric_override_count: number;
  column_override_count: number;
  updated_at?: string | null;
  override_file?: string | null;
  notes: string[];
}

export interface OrgTemplateApplyResponse {
  org: OrgSummaryResponse;
  template: TemplateCatalogEntry;
  bootstrap_applied: boolean;
  ingested_documents: number;
  notes: string[];
}

export interface BillingPriceSelectionResponse {
  org: OrgSummaryResponse;
  selected_price: {
    currency: "USD" | "VND";
    cycle: "monthly" | "yearly";
    amount: number;
    price_id?: string | null;
  };
  trial_started: boolean;
  next_action: string;
  notes: string[];
}

export interface BillingCheckoutSessionResponse {
  org: OrgSummaryResponse;
  selected_price: {
    currency: "USD" | "VND";
    cycle: "monthly" | "yearly";
    amount: number;
    price_id?: string | null;
  };
  mode: string;
  session_id: string;
  checkout_url?: string | null;
  success_url: string;
  cancel_url: string;
  missing_config: string[];
  next_action: string;
  preview_payload: Record<string, any>;
  notes: string[];
}

export interface BillingPortalSessionResponse {
  org_id: string;
  mode: string;
  portal_url?: string | null;
  return_url: string;
  missing_config: string[];
  next_action: string;
  preview_payload: Record<string, any>;
  notes: string[];
}


// ─── W9 Control-Plane types ────────────────────────────────────────────────────

export interface ArtifactSummary {
  id: string;
  type: 'investigation' | 'data_health' | 'import_plan' | 'web_fusion' | 'board_pack' | 'monthly_close';
  title: string;
  status: 'pending' | 'saved' | 'failed' | 'archived' | 'degraded';
  summary?: string | null;
  created_by: string;
  created_at: string;
}

export interface ArtifactEvidence {
  source_type: 'sql' | 'rag' | 'metric' | 'web';
  source_ref: string;
  citation: string;
  confidence: number;
}

export interface ArtifactLineage {
  query_id: string;
  semantic_version: string;
  dataset_version: string;
  cache_key: string;
  prompt_version: string;
}

export interface ArtifactDetail extends ArtifactSummary {
  content: Record<string, unknown>;
  evidence: ArtifactEvidence[];
  lineage: ArtifactLineage;
}

export interface ArtifactListResponse {
  artifacts: ArtifactSummary[];
  count: number;
}

export interface ArtifactSeries {
  id: string;
  tenant_id: string;
  kind: 'board_pack' | 'monthly_close' | 'data_health';
  title: string;
  frequency: 'monthly' | 'quarterly';
  enabled: boolean;
  owner_user_id: string;
  config: Record<string, any>;
  created_at: string;
  updated_at: string;
}

export interface ArtifactSeriesRun {
  id: string;
  series_id: string;
  tenant_id: string;
  period_key: string;
  artifact_id?: string | null;
  status: 'pending' | 'saved' | 'failed' | 'degraded';
  data_as_of?: string | null;
  batch_id: string;
  error?: string | null;
  created_at: string;
}

export interface ArtifactSeriesListResponse {
  series: ArtifactSeries[];
  count: number;
}

export interface ArtifactSeriesDetailResponse {
  series: ArtifactSeries;
  runs: ArtifactSeriesRun[];
}

export interface ArtifactSeriesPreviewResponse {
  series: ArtifactSeries;
  period_key: string;
  preview: boolean;
  reused: boolean;
  run: ArtifactSeriesRun | null;
  artifact: ArtifactDetail;
  status: 'saved' | 'degraded' | 'failed';
  data_as_of?: string | null;
  batch_id?: string | null;
  error?: string | null;
}

export interface OrgMemoryEntry {
  id: string;
  tenant_id: string;
  category: 'glossary' | 'entity_alias' | 'metric_definition';
  key: string;
  value: string;
  aliases: string[];
  status: 'proposed' | 'approved' | 'deprecated';
  confidence?: number | null;
  source: string;
  created_by: string;
  approved_by: string;
  created_at: string;
  formula_expression?: string;
  value_type?: string;
}

export interface OrgMemoryListResponse {
  entries: OrgMemoryEntry[];
  count: number;
}

// Agent-run responses are the artifact's to_dict() shape (id + nested content +
// evidence + lineage) — identical to GET /api/artifacts/{id}. Cards read
// `result.id` so the inline "Xuất PDF" funnels through the same backend export
// as the Reports tab (no client-side divergence).
export interface DataHealthResult extends ArtifactDetail {
  error?: string;
}

export interface InvestigationResult extends ArtifactDetail {
  error?: string;
}

// --- Mechanical dashboard (A) ---
export interface DataIssueRecord {
  id: string;
  title: string;
  severity: 'critical' | 'high' | 'medium' | 'low';
  scope: Record<string, any>;
  impacted: Record<string, any>;
  sample_values: string[];
  affected_kpis: string[];
  business_impact?: string | null;
  likely_cause: string;
  remediation_steps: string[];
  actions: Array<Record<string, any>>;
  owner?: string | null;
  status: 'open' | 'resolved' | 'accepted';
  source_batch_id?: string | null;
  created_at: string;
  resolved_at?: string | null;
  evidence: Array<Record<string, any>>;
}

export interface DashboardDrillContext {
  metric: string;
  filters: Record<string, any>;
  period: Record<string, any>;
  entity: Record<string, any>;
}

export interface DashboardMetricCard {
  metric_id: string;
  label: string;
  value?: number | null;
  unit_metadata?: MetricUnit | null;
  comparison_period?: string | null;
  change_abs?: number | null;
  change_pct?: number | null;
  freshness_ts?: string | null;
  drill_context: DashboardDrillContext;
  state: 'ok' | 'partial' | 'locked';
  state_note?: string | null;
  ask_orca_question: string;
}

export interface DashboardChartPanel {
  chart_id: string;
  title: string;
  description: string;
  state: 'ok' | 'partial' | 'locked';
  state_note?: string | null;
  freshness_ts?: string | null;
  columns: string[];
  column_labels: Record<string, string>;
  rows: Record<string, any>[];
  charts: ChartConfig[];
  unit_metadata: Record<string, MetricUnit>;
  drill_context: DashboardDrillContext;
  ask_orca_question: string;
}

export interface OrgDashboardResponse {
  org_id: string;
  template: string;
  supported: boolean;
  checked_at: string;
  freshness_ts?: string | null;
  data_issue_count: number;
  issues: DataIssueRecord[];
  cards: DashboardMetricCard[];
  charts: DashboardChartPanel[];
  ai_summary?: string | null;
  note?: string | null;
}
