import { upload as uploadToVercelBlob } from '@vercel/blob/client';
import { API_BASE_URL, apiClient } from './apiClient';
import type {
  ApiResponse,
  CapabilitiesData,
  ExcelExtractionResponse,
  FileCategory,
  FileValidationResult,
  HealthData,
  MismatchedUtrBulkDeleteResponse,
  MismatchedUtrCountResponse,
  MismatchedUtrDeleteResponse,
  MismatchedUtrListResponse,
  PDFExtractionResponse,
  ReconciliationDuplicatesPage,
  ReconciliationHistoryPage,
  ReconciliationRunRequest,
  ReconciliationSessionDetail,
  ReconciliationSummary,
  ReconciliationTransactionsPage,
  ReportGenerateRequest,
  ReportListPage,
  ReportMetadata,
  UploadResponse,
} from '@/types/api';

export async function fetchHealth(signal?: AbortSignal): Promise<ApiResponse<HealthData>> {
  const { data } = await apiClient.get<ApiResponse<HealthData>>('/health', { signal });
  return data;
}

export async function fetchCapabilities(
  signal?: AbortSignal
): Promise<ApiResponse<CapabilitiesData>> {
  const { data } = await apiClient.get<ApiResponse<CapabilitiesData>>(
    '/system/capabilities',
    { signal }
  );
  return data;
}

export async function uploadSourceFile(
  file: File,
  options?: {
    sessionId?: string | null;
    expectedCategory?: FileCategory;
    useBlobUpload?: boolean;
    onProgress?: (percent: number) => void;
    signal?: AbortSignal;
  }
): Promise<ApiResponse<UploadResponse>> {
  if (options?.useBlobUpload) {
    const safeName = file.name.replace(/[^a-zA-Z0-9._-]/g, '_');
    const blob = await uploadToVercelBlob(`utr-uploads/${safeName}`, file, {
      access: 'private',
      handleUploadUrl: `${API_BASE_URL}/uploads/blob-token`,
      multipart: file.size > 5 * 1024 * 1024,
      abortSignal: options?.signal,
      onUploadProgress: (evt) => {
        if (options?.onProgress) {
          options.onProgress(Math.min(95, Math.round(evt.percentage)));
        }
      },
    });

    const { data } = await apiClient.post<ApiResponse<UploadResponse>>(
      '/uploads/blob-complete',
      {
        blob_url: blob.url,
        filename: file.name,
        content_type: file.type || blob.contentType || null,
        session_id: options?.sessionId || null,
        expected_category: options?.expectedCategory || null,
      },
      {
        signal: options?.signal,
        timeout: 180000,
      }
    );
    options?.onProgress?.(100);
    return data;
  }

  const formData = new FormData();
  formData.append('file', file);
  if (options?.sessionId) {
    formData.append('session_id', options.sessionId);
  }
  if (options?.expectedCategory) {
    formData.append('expected_category', options.expectedCategory);
  }

  const { data } = await apiClient.post<ApiResponse<UploadResponse>>(
    '/files/upload',
    formData,
    {
      headers: { 'Content-Type': 'multipart/form-data' },
      signal: options?.signal,
      onUploadProgress: (evt) => {
        if (options?.onProgress && evt.total) {
          const pct = Math.min(100, Math.round((evt.loaded / evt.total) * 100));
          options.onProgress(pct);
        }
      },
    }
  );
  return data;
}

export async function deleteUploadedFile(
  fileId: string
): Promise<ApiResponse<{ file_id: string; deleted: boolean }>> {
  const { data } = await apiClient.delete<
    ApiResponse<{ file_id: string; deleted: boolean }>
  >(`/uploads/${fileId}`);
  return data;
}

export async function validateFileOnServer(
  file: File
): Promise<ApiResponse<FileValidationResult>> {
  const formData = new FormData();
  formData.append('file', file);
  const { data } = await apiClient.post<ApiResponse<FileValidationResult>>(
    '/files/validate',
    formData,
    { headers: { 'Content-Type': 'multipart/form-data' } }
  );
  return data;
}

export async function extractExcelFile(params: {
  fileId: string;
  sheetName?: string | null;
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}): Promise<ApiResponse<ExcelExtractionResponse>> {
  const { data } = await apiClient.post<ApiResponse<ExcelExtractionResponse>>(
    '/extraction/excel',
    {
      file_id: params.fileId,
      sheet_name: params.sheetName || null,
      limit: params.limit ?? 50,
      offset: params.offset ?? 0,
    },
    { signal: params.signal, timeout: 120000 }
  );
  return data;
}

export async function extractPdfFile(params: {
  fileId: string;
  useOcr?: boolean;
  ocrConfidenceThreshold?: number;
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}): Promise<ApiResponse<PDFExtractionResponse>> {
  const { data } = await apiClient.post<ApiResponse<PDFExtractionResponse>>(
    '/extraction/pdf',
    {
      file_id: params.fileId,
      use_ocr: params.useOcr ?? false,
      ocr_confidence_threshold: params.ocrConfidenceThreshold ?? 75,
      limit: params.limit ?? 50,
      offset: params.offset ?? 0,
    },
    { signal: params.signal, timeout: 120000 }
  );
  return data;
}

export async function runReconciliation(
  payload: ReconciliationRunRequest,
  signal?: AbortSignal
): Promise<ApiResponse<ReconciliationSessionDetail>> {
  const { data } = await apiClient.post<ApiResponse<ReconciliationSessionDetail>>(
    '/reconciliation/run',
    payload,
    { signal, timeout: 120000 }
  );
  return data;
}

export async function fetchReconciliationSession(
  sessionId: string,
  signal?: AbortSignal
): Promise<ApiResponse<ReconciliationSessionDetail>> {
  const { data } = await apiClient.get<ApiResponse<ReconciliationSessionDetail>>(
    `/reconciliation/${sessionId}`,
    { signal }
  );
  return data;
}

export async function fetchReconciliationSummary(
  sessionId: string,
  signal?: AbortSignal
): Promise<ApiResponse<ReconciliationSummary>> {
  const { data } = await apiClient.get<ApiResponse<ReconciliationSummary>>(
    `/reconciliation/${sessionId}/summary`,
    { signal }
  );
  return data;
}

export async function fetchReconciliationTransactions(params: {
  sessionId: string;
  status?: string | null;
  q?: string | null;
  needsManualReview?: boolean | null;
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}): Promise<ApiResponse<ReconciliationTransactionsPage>> {
  const query: Record<string, string | number | boolean> = {
    limit: params.limit ?? 50,
    offset: params.offset ?? 0,
  };
  if (params.status) query.status = params.status;
  if (params.q && params.q.trim()) query.q = params.q.trim();
  if (typeof params.needsManualReview === 'boolean') {
    query.needs_manual_review = params.needsManualReview;
  }

  const { data } = await apiClient.get<ApiResponse<ReconciliationTransactionsPage>>(
    `/reconciliation/${params.sessionId}/transactions`,
    { params: query, signal: params.signal }
  );
  return data;
}

export async function fetchReconciliationDuplicates(params: {
  sessionId: string;
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}): Promise<ApiResponse<ReconciliationDuplicatesPage>> {
  const { data } = await apiClient.get<ApiResponse<ReconciliationDuplicatesPage>>(
    `/reconciliation/${params.sessionId}/duplicates`,
    {
      params: { limit: params.limit ?? 50, offset: params.offset ?? 0 },
      signal: params.signal,
    }
  );
  return data;
}

export async function fetchReconciliationHistory(
  signal?: AbortSignal
): Promise<ApiResponse<ReconciliationHistoryPage>> {
  const { data } = await apiClient.get<ApiResponse<ReconciliationHistoryPage>>(
    '/reconciliation/history',
    { signal }
  );
  return data;
}

export async function deleteReconciliationSession(
  sessionId: string
): Promise<ApiResponse<{ session_id: string; deleted: boolean }>> {
  const { data } = await apiClient.delete<
    ApiResponse<{ session_id: string; deleted: boolean }>
  >(`/reconciliation/${sessionId}`);
  return data;
}

export async function fetchReportsList(
  signal?: AbortSignal
): Promise<ApiResponse<ReportListPage>> {
  const { data } = await apiClient.get<ApiResponse<ReportListPage>>('/reports', {
    signal,
  });
  return data;
}

export async function generateReport(
  jobId: string,
  payload: ReportGenerateRequest
): Promise<ApiResponse<ReportMetadata>> {
  const { data } = await apiClient.post<ApiResponse<ReportMetadata>>(
    `/reports/${jobId}/generate`,
    payload
  );
  return data;
}

export async function downloadReportFile(report: ReportMetadata): Promise<void> {
  const response = await apiClient.get<Blob>(`/reports/${report.report_id}/download`, {
    params: { session_id: report.job_id },
    responseType: 'blob',
  });
  const blobUrl = window.URL.createObjectURL(response.data);
  const link = document.createElement('a');
  link.href = blobUrl;
  link.download = report.filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(blobUrl);
}

export async function fetchMismatchedUtrs(
  q?: string,
  signal?: AbortSignal
): Promise<ApiResponse<MismatchedUtrListResponse>> {
  const params = q && q.trim() ? { q: q.trim() } : undefined;
  const { data } = await apiClient.get<ApiResponse<MismatchedUtrListResponse>>(
    '/mismatched-utrs',
    { params, signal }
  );
  return data;
}

export async function fetchMismatchedUtrsCount(
  signal?: AbortSignal
): Promise<ApiResponse<MismatchedUtrCountResponse>> {
  const { data } = await apiClient.get<ApiResponse<MismatchedUtrCountResponse>>(
    '/mismatched-utrs/count',
    { signal }
  );
  return data;
}

export async function deleteMismatchedUtr(
  utrNumber: string
): Promise<ApiResponse<MismatchedUtrDeleteResponse>> {
  const { data } = await apiClient.delete<ApiResponse<MismatchedUtrDeleteResponse>>(
    `/mismatched-utrs/${encodeURIComponent(utrNumber)}`
  );
  return data;
}

export async function bulkDeleteMismatchedUtrs(
  utrNumbers: string[]
): Promise<ApiResponse<MismatchedUtrBulkDeleteResponse>> {
  const { data } = await apiClient.post<ApiResponse<MismatchedUtrBulkDeleteResponse>>(
    '/mismatched-utrs/bulk-delete',
    { utr_numbers: utrNumbers }
  );
  return data;
}
