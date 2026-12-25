/** Shared TypeScript interfaces mirroring FastAPI Pydantic schemas. */

export interface ResponseMeta {
  request_id: string;
  timestamp: string;
  api_version: string;
}

export interface ApiErrorPayload {
  code: string;
  message: string;
  details?: unknown;
}

export interface ApiResponse<T> {
  success: boolean;
  data: T | null;
  message: string;
  error: ApiErrorPayload | null;
  meta: ResponseMeta;
}

export interface DependencyStatus {
  name: string;
  available: boolean;
  version: string | null;
  note: string | null;
}

export interface HealthData {
  status: 'healthy' | 'degraded' | string;
  service: string;
  version: string;
  environment: string;
  persistent_storage_enabled: boolean;
  max_upload_size_mb: number;
  tesseract_ocr: DependencyStatus;
  dependencies: DependencyStatus[];
}

export interface ModuleReadiness {
  module: string;
  phase: string;
  status: 'active' | 'planned' | string;
  description: string;
}

export interface CapabilitiesData {
  allowed_excel_extensions: string[];
  allowed_pdf_extensions: string[];
  max_upload_size_mb: number;
  retention_minutes: number;
  persistent_storage_enabled: boolean;
  blob_uploads_enabled?: boolean;
  modules: ModuleReadiness[];
}

export type FileCategory = 'excel' | 'pdf';

export interface UploadResponse {
  file_id: string;
  session_id: string;
  sanitized_filename: string;
  category: FileCategory;
  extension: string;
  mime_type: string;
  size_bytes: number;
  stored_ephemerally: boolean;
  checks_passed: string[];
  warnings: string[];
}

export interface FileValidationResult {
  valid: boolean;
  file_id: string;
  sanitized_filename: string;
  category: FileCategory;
  extension: string;
  mime_type: string;
  size_bytes: number;
  signature_verified: boolean;
  checks_passed: string[];
  warnings: string[];
  note: string;
}

export interface ColumnMetadata {
  name: string;
  inferred_type: string;
  sample_values: string[];
  null_count: number;
}

export interface SuggestedMapping {
  utr_column: string | null;
  amount_column: string | null;
  date_column: string | null;
  description_column: string | null;
}

export interface ExcelExtractionResponse {
  file_id: string;
  file_type: string;
  sheet_names: string[];
  selected_sheet: string;
  header_row_index: number;
  headers: string[];
  columns: ColumnMetadata[];
  suggested_mapping: SuggestedMapping;
  rows: Array<Record<string, unknown>>;
  total_rows: number;
  limit: number;
  offset: number;
  warnings: string[];
}

export interface PDFPageDiagnostics {
  page_number: number;
  method: string;
  char_count: number;
  tables_found: number;
  ocr_confidence: number | null;
  needs_manual_verification: boolean;
  warning: string | null;
}

export interface PDFExtractionResponse {
  file_id: string;
  page_count: number;
  extraction_method: string;
  ocr_used: boolean;
  ocr_available: boolean;
  requires_manual_mapping: boolean;
  needs_manual_verification: boolean;
  mean_ocr_confidence: number | null;
  headers: string[];
  columns: ColumnMetadata[];
  suggested_mapping: SuggestedMapping;
  rows: Array<Record<string, unknown>>;
  total_rows: number;
  limit: number;
  offset: number;
  removed_headers_footers: string[];
  pages: PDFPageDiagnostics[];
  extracted_text: string;
  warnings: string[];
}

export type MatchCategory =
  | 'MATCHED'
  | 'AMOUNT_MISMATCH'
  | 'MISSING_IN_EXCEL'
  | 'MISSING_IN_PDF'
  | 'MISSING_RRN';

export type ReconciliationStatus =
  | 'created'
  | 'files_uploaded'
  | 'queued'
  | 'processing'
  | 'completed'
  | 'failed';

export interface SourceMappingInput {
  utr_column?: string | null;
  amount_column?: string | null;
  date_column?: string | null;
  description_column?: string | null;
  sheet_name?: string | null;
}

export interface ReconciliationRunRequest {
  session_id?: string | null;
  excel_file_id: string;
  pdf_file_id: string;
  excel_file_ids?: string[];
  pdf_file_ids?: string[];
  job_name?: string | null;
  excel_mapping: SourceMappingInput;
  pdf_mapping: SourceMappingInput;
  amount_tolerance: string;
  case_sensitive_utr: boolean;
  strip_separators: boolean;
  detect_duplicates: boolean;
  aggregate_partial_payments: boolean;
  use_ocr: boolean;
  cleanup_source_files: boolean;
  preview_limit?: number;
}

export interface SourceTransactionAudit {
  source: string;
  row_number: number;
  page_number: number | null;
  raw_utr: string;
  normalized_utr: string | null;
  raw_amount: string;
  amount: string | null;
  date: string | null;
  description: string | null;
  valid: boolean;
  source_filename?: string | null;
  warnings: string[];
  errors: string[];
  original_data: Record<string, unknown>;
}

export interface ReconciledTransactionItem {
  utr_number: string;
  status: MatchCategory;
  excel_amount: string | null;
  pdf_amount: string | null;
  difference: string | null;
  absolute_difference: string | null;
  excel_count: number;
  pdf_count: number;
  is_duplicate_in_excel: boolean;
  is_duplicate_in_pdf: boolean;
  is_aggregated: boolean;
  is_partial_payment: boolean;
  needs_manual_review: boolean;
  notes: string[];
  excel_transactions: SourceTransactionAudit[];
  pdf_transactions: SourceTransactionAudit[];
}

export interface DuplicateGroupItem {
  utr_number: string;
  excel_count: number;
  pdf_count: number;
  duplicate_in_excel: boolean;
  duplicate_in_pdf: boolean;
  excel_total: string;
  pdf_total: string;
  aggregated_in_reconciliation: boolean;
  needs_manual_review: boolean;
  excel_transactions: SourceTransactionAudit[];
  pdf_transactions: SourceTransactionAudit[];
}

export interface ReconciliationSummary {
  session_id: string;
  total_excel_records: number;
  total_pdf_records: number;
  invalid_excel_records: number;
  invalid_pdf_records: number;
  unique_excel_utr_count: intOrNumber;
  unique_pdf_utr_count: number;
  total_reconciled_groups: number;
  matched_count: number;
  amount_mismatch_count: number;
  missing_in_excel_count: number;
  missing_in_pdf_count: number;
  missing_rrn_count?: number;
  duplicate_utr_excel_count: number;
  duplicate_utr_pdf_count: number;
  duplicate_extra_excel_rows: number;
  duplicate_extra_pdf_rows: number;
  partial_payment_match_count: number;
  manual_review_count: number;
  total_excel_amount: string;
  total_pdf_amount: string;
  total_matched_excel_amount: string;
  total_matched_pdf_amount: string;
  total_absolute_discrepancy: string;
  net_variance: string;
  match_rate_percent: number;
  execution_time_ms: number;
}

type intOrNumber = number;

export interface ReconciliationSessionFile {
  file_id: string;
  sanitized_filename: string;
  category: string;
  extension: string;
  size_bytes: number;
  uploaded_at: string;
}

export interface MismatchedUtrItem {
  utr_number: string;
  transaction_date?: string | null;
  amount_difference?: string | null;
}

export interface MismatchedUtrListResponse {
  items: MismatchedUtrItem[];
  total: number;
  total_stored?: number | null;
  search_query?: string | null;
}

export interface MismatchedUtrCountResponse {
  count: number;
}

export interface MismatchedUtrDeleteResponse {
  utr_number: string;
  deleted: boolean;
}

export interface MismatchedUtrBulkDeleteResponse {
  deleted_utrs: string[];
  deleted_count: number;
}

export interface MismatchedUtrPersistenceStatus {
  attempted: number;
  inserted: number;
  skipped_duplicates: number;
  saved: boolean;
  error?: string | null;
}

export interface ReconciliationSessionDetail {
  session_id: string;
  job_name: string | null;
  status: ReconciliationStatus;
  created_at: string;
  updated_at: string;
  files: ReconciliationSessionFile[];
  mapping_used: Record<string, unknown> | null;
  summary: ReconciliationSummary | null;
  mismatched_utrs_persistence?: MismatchedUtrPersistenceStatus | null;
}

export interface ReconciliationTransactionsPage {
  session_id: string;
  items: ReconciledTransactionItem[];
  total: number;
  limit: number;
  offset: number;
  status_filter: string | null;
  search_query: string | null;
  needs_manual_review: boolean | null;
}

export interface ReconciliationDuplicatesPage {
  session_id: string;
  items: DuplicateGroupItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface ReconciliationHistoryItem {
  job_id: string;
  job_name: string;
  excel_filename: string | null;
  pdf_filename: string | null;
  status: ReconciliationStatus;
  created_at: string;
  total_records: number;
  matched_count: number;
  mismatched_count: number;
  missing_count: number;
  duplicate_count: number;
  discrepancy_count: number;
  mismatch_discrepancy_amount?: string;
  missing_discrepancy_amount?: string;
  total_absolute_discrepancy: string;
}

export interface ReconciliationHistoryPage {
  items: ReconciliationHistoryItem[];
  total: number;
  persistence_enabled: boolean;
  implementation_phase: string;
}

export type ReportFormat = 'xlsx' | 'csv' | 'pdf';
export type ReportScope = 'all' | 'summary' | 'discrepancies' | 'missing' | 'duplicates';

export interface ReportGenerateRequest {
  format: ReportFormat;
  scope: ReportScope;
  include_matched?: boolean;
  include_discrepancies?: boolean;
  include_summary_sheet?: boolean;
  report_title?: string | null;
}

export interface ReportMetadata {
  report_id: string;
  job_id: string;
  format: ReportFormat;
  scope: ReportScope;
  filename: string;
  content_type: string;
  generated_at: string;
  size_bytes: number;
  implementation_phase: string;
}

export interface ReportListPage {
  items: ReportMetadata[];
  total: number;
  persistence_enabled: boolean;
  implementation_phase: string;
}

export type CurrencyCode = 'INR' | 'USD' | 'EUR' | 'GBP';

export interface AppPreferences {
  currency: CurrencyCode;
  defaultDetectDuplicates: boolean;
  defaultAggregatePartialPayments: boolean;
  defaultAmountTolerance: string;
  defaultStripSeparators: boolean;
  defaultCleanupSourceFiles: boolean;
}

/* Legacy Phase 1 helper types retained for standalone reusable components */
export type MatchingMode = 'exact' | 'normalized_utr' | 'fuzzy_assisted';

export interface SourceColumnMapping {
  utrColumn: string;
  amountColumn: string;
  dateColumn: string;
  descriptionColumn: string;
}

export interface ReconciliationConfigState {
  matchingMode: MatchingMode;
  amountTolerance: string;
  caseSensitiveUtr: boolean;
  stripWhitespaceAndHyphens: boolean;
  detectDuplicates: boolean;
  includeUnmatchedRecords: boolean;
}

export interface SelectedFileState {
  file: File;
  category: FileCategory;
  validationStatus: 'idle' | 'validating' | 'valid' | 'invalid';
  validationResult: FileValidationResult | null;
  errorMessage: string | null;
}
