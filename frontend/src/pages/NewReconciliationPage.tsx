import { useCallback, useEffect, useRef, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import {
  ChevronLeft,
  ChevronRight,
  AlertCircle,
  Loader2,
  PlayCircle,
  CheckCircle2,
  RotateCcw,
  FileSpreadsheet,
  FileText,
  ScanText,
} from 'lucide-react';
import { PageHeader } from '@/components/common/PageHeader';
import { Card, CardBody, CardHeader } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { FileUploadCard, type UploadedFileState } from '@/features/upload/FileUploadCard';
import { ReconciliationResultsView } from '@/features/reconciliation/ReconciliationResultsView';
import { usePreferences } from '@/context/PreferencesContext';
import { useToast } from '@/context/ToastContext';
import { useSystemStatus } from '@/hooks/useSystemStatus';
import {
  deleteUploadedFile,
  extractExcelFile,
  extractPdfFile,
  fetchCapabilities,
  fetchReconciliationSession,
  runReconciliation,
  uploadSourceFile,
} from '@/services/reconciliationApi';
import { extractApiErrorMessage } from '@/services/apiClient';
import type {
  ExcelExtractionResponse,
  PDFExtractionResponse,
  ReconciliationSessionDetail,
} from '@/types/api';
import {
  ALL_SUPPORTED_ACCEPT,
  ALL_SUPPORTED_EXTENSIONS,
  cn,
  WORKFLOW_STEPS,
} from '@/utils/format';

export function NewReconciliationPage() {
  const { sessionId: routeSessionId } = useParams<{ sessionId?: string }>();
  const { preferences } = usePreferences();
  const { notify } = useToast();
  const { capabilities } = useSystemStatus();
  const capabilitiesRef = useRef(capabilities);
  capabilitiesRef.current = capabilities;

  const [activeStep, setActiveStep] = useState<number>(1);
  const [sessionId, setSessionId] = useState<string | null>(routeSessionId ?? null);
  const sessionIdRef = useRef<string | null>(routeSessionId ?? null);
  sessionIdRef.current = sessionId;

  // Step 1: Uploaded files (supports multiple files per category)
  const [excelFiles, setExcelFiles] = useState<UploadedFileState[]>([]);
  const [pdfFiles, setPdfFiles] = useState<UploadedFileState[]>([]);

  // Step 2: Extraction results
  const [excelExtract, setExcelExtract] = useState<ExcelExtractionResponse | null>(null);
  const [pdfExtract, setPdfExtract] = useState<PDFExtractionResponse | null>(null);
  const [extracting, setExtracting] = useState(false);
  const [extractError, setExtractError] = useState<string | null>(null);
  const [forceOcr, setForceOcr] = useState(false);

  // Step 3: Column Mapping
  const [selectedSheet, setSelectedSheet] = useState<string>('');
  const [excelUtrCol, setExcelUtrCol] = useState<string>('');
  const [excelAmountCol, setExcelAmountCol] = useState<string>('');
  const [excelDateCol, setExcelDateCol] = useState<string>('');
  const [excelDescCol, setExcelDescCol] = useState<string>('');
  const [pdfUtrCol, setPdfUtrCol] = useState<string>('');
  const [pdfAmountCol, setPdfAmountCol] = useState<string>('');
  const [pdfDateCol, setPdfDateCol] = useState<string>('');
  const [pdfDescCol, setPdfDescCol] = useState<string>('');

  // Step 4: Configuration (initialized from persisted user preferences)
  const [jobName, setJobName] = useState<string>('');
  const [detectDuplicates, setDetectDuplicates] = useState<boolean>(
    preferences.defaultDetectDuplicates
  );
  const [aggregatePartials, setAggregatePartials] = useState<boolean>(
    preferences.defaultAggregatePartialPayments
  );
  const [amountTolerance, setAmountTolerance] = useState<string>(
    preferences.defaultAmountTolerance
  );
  const [stripSeparators, setStripSeparators] = useState<boolean>(
    preferences.defaultStripSeparators
  );
  const [caseSensitive, setCaseSensitive] = useState<boolean>(false);
  const [cleanupSourceFiles, setCleanupSourceFiles] = useState<boolean>(
    preferences.defaultCleanupSourceFiles
  );

  // Step 5 & 6: Execution & Results
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [completedSession, setCompletedSession] =
    useState<ReconciliationSessionDetail | null>(null);
  const [loadingExisting, setLoadingExisting] = useState(false);

  // If navigated directly to /reconciliations/:sessionId, load existing results
  useEffect(() => {
    if (!routeSessionId) return;
    const controller = new AbortController();
    setLoadingExisting(true);
    fetchReconciliationSession(routeSessionId, controller.signal)
      .then((res) => {
        if (res.data && res.data.summary) {
          setSessionId(res.data.session_id);
          setCompletedSession(res.data);
          setJobName(res.data.job_name || '');
          setActiveStep(6);
        }
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        notify({
          type: 'error',
          title: 'Session unavailable',
          message: extractApiErrorMessage(err),
        });
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingExisting(false);
      });
    return () => controller.abort();
  }, [routeSessionId, notify]);

  const uploadSingleFile = useCallback(
    async (
      file: File,
      category: 'excel' | 'pdf',
      setter: React.Dispatch<React.SetStateAction<UploadedFileState[]>>
    ): Promise<string | null> => {
      const matchesTarget = (item: UploadedFileState) =>
        item.file.name === file.name && item.file.size === file.size;

      setter((prev) => {
        const idx = prev.findIndex(matchesTarget);
        const nextItem: UploadedFileState = {
          file,
          status: 'uploading',
          progress: 0,
          uploadResponse: null,
          errorMessage: null,
        };
        if (idx >= 0) {
          const copy = [...prev];
          copy[idx] = nextItem;
          return copy;
        }
        return [...prev, nextItem];
      });

      try {
        const isVercelProd =
          typeof window !== 'undefined' &&
          window.location.hostname.endsWith('.vercel.app');
        let activeCaps = capabilitiesRef.current;
        if (isVercelProd && (!activeCaps || (!activeCaps.blob_uploads_enabled && file.size > 4.5 * 1024 * 1024))) {
          try {
            const capRes = await fetchCapabilities();
            if (capRes.data) {
              activeCaps = capRes.data;
              capabilitiesRef.current = capRes.data;
            }
          } catch {
            // Fall through to current state / error handling below
          }
        }
        const blobEnabled = Boolean(activeCaps?.blob_uploads_enabled);
        if (isVercelProd && !blobEnabled && file.size > 4.5 * 1024 * 1024) {
          throw new Error(
            'Files larger than 4.5 MB on Vercel require Vercel Blob direct uploads (BLOB_READ_WRITE_TOKEN).'
          );
        }

        const res = await uploadSourceFile(file, {
          sessionId: sessionIdRef.current,
          expectedCategory: category,
          useBlobUpload: blobEnabled,
          onProgress: (progress) => {
            setter((prev) =>
              prev.map((item) => (matchesTarget(item) ? { ...item, progress } : item))
            );
          },
        });
        if (res.data) {
          sessionIdRef.current = res.data.session_id;
          setSessionId(res.data.session_id);
          const uploadedData = res.data;
          setter((prev) =>
            prev.map((item) =>
              matchesTarget(item)
                ? {
                    file,
                    status: 'uploaded',
                    progress: 100,
                    uploadResponse: uploadedData,
                    errorMessage: null,
                  }
                : item
            )
          );
          notify({
            type: 'success',
            title: `${category === 'excel' ? 'Ledger' : 'Bank statement'} uploaded`,
            message: `${res.data.sanitized_filename} passed security checks.`,
          });
          return res.data.session_id;
        }
      } catch (err) {
        const msg = extractApiErrorMessage(err);
        setter((prev) =>
          prev.map((item) =>
            matchesTarget(item)
              ? {
                  file,
                  status: 'error',
                  progress: 0,
                  uploadResponse: null,
                  errorMessage: msg,
                }
              : item
          )
        );
        notify({ type: 'error', title: 'Upload failed', message: `${file.name}: ${msg}` });
      }
      return null;
    },
    [notify]
  );

  const performBatchUpload = useCallback(
    async (
      files: File[],
      category: 'excel' | 'pdf',
      setter: React.Dispatch<React.SetStateAction<UploadedFileState[]>>
    ) => {
      if (files.length === 0) return;
      const [first, ...rest] = files;
      if (!sessionIdRef.current) {
        await uploadSingleFile(first, category, setter);
        if (rest.length > 0) {
          await Promise.all(rest.map((f) => uploadSingleFile(f, category, setter)));
        }
      } else {
        await Promise.all(files.map((f) => uploadSingleFile(f, category, setter)));
      }
    },
    [uploadSingleFile]
  );

  const handleRemoveFile = async (
    index: number,
    files: UploadedFileState[],
    setter: React.Dispatch<React.SetStateAction<UploadedFileState[]>>,
    clearExtract: () => void
  ) => {
    const target = files[index];
    const fileId = target?.uploadResponse?.file_id;
    setter((prev) => prev.filter((_, i) => i !== index));
    clearExtract();
    if (fileId) {
      try {
        await deleteUploadedFile(fileId);
      } catch {
        // Ignore if already purged
      }
    }
  };

  const runExtraction = useCallback(
    async (opts?: { sheetName?: string; useOcr?: boolean }) => {
      const exIds = excelFiles
        .map((f) => f.uploadResponse?.file_id)
        .filter((id): id is string => Boolean(id));
      const pdIds = pdfFiles
        .map((f) => f.uploadResponse?.file_id)
        .filter((id): id is string => Boolean(id));
      if (exIds.length === 0 || pdIds.length === 0) return;

      setExtracting(true);
      setExtractError(null);
      try {
        const [exResults, pdResults] = await Promise.all([
          Promise.all(
            exIds.map((fileId, idx) =>
              extractExcelFile({
                fileId,
                sheetName: idx === 0 ? (opts?.sheetName ?? (selectedSheet || undefined)) : undefined,
                limit: 25,
              })
            )
          ),
          Promise.all(
            pdIds.map((fileId) =>
              extractPdfFile({
                fileId,
                useOcr: opts?.useOcr ?? forceOcr,
                limit: 25,
              })
            )
          ),
        ]);

        const exPayloads = exResults
          .map((r) => r.data)
          .filter((d): d is ExcelExtractionResponse => Boolean(d));
        if (exPayloads.length > 0) {
          const firstEx = exPayloads[0];
          const mergedHeaders = Array.from(
            new Set(exPayloads.flatMap((p) => p.headers))
          );
          const mergedEx: ExcelExtractionResponse = {
            ...firstEx,
            headers: mergedHeaders,
            rows: exPayloads.flatMap((p) => p.rows),
            total_rows: exPayloads.reduce((sum, p) => sum + p.total_rows, 0),
            warnings: Array.from(new Set(exPayloads.flatMap((p) => p.warnings))),
            suggested_mapping: {
              utr_column:
                exPayloads.find((p) => p.suggested_mapping.utr_column)?.suggested_mapping
                  .utr_column ?? null,
              amount_column:
                exPayloads.find((p) => p.suggested_mapping.amount_column)?.suggested_mapping
                  .amount_column ?? null,
              date_column:
                exPayloads.find((p) => p.suggested_mapping.date_column)?.suggested_mapping
                  .date_column ?? null,
              description_column:
                exPayloads.find((p) => p.suggested_mapping.description_column)
                  ?.suggested_mapping.description_column ?? null,
            },
          };
          setExcelExtract(mergedEx);
          setSelectedSheet(firstEx.selected_sheet);
          setExcelUtrCol(mergedEx.suggested_mapping.utr_column || '');
          setExcelAmountCol(mergedEx.suggested_mapping.amount_column || '');
          setExcelDateCol(mergedEx.suggested_mapping.date_column || '');
          setExcelDescCol(mergedEx.suggested_mapping.description_column || '');
        }

        const pdPayloads = pdResults
          .map((r) => r.data)
          .filter((d): d is PDFExtractionResponse => Boolean(d));
        if (pdPayloads.length > 0) {
          const firstPd = pdPayloads[0];
          const mergedHeaders = Array.from(
            new Set(pdPayloads.flatMap((p) => p.headers))
          );
          const ocrConfValues = pdPayloads
            .map((p) => p.mean_ocr_confidence)
            .filter((v): v is number => v !== null);
          const avgOcrConf =
            ocrConfValues.length > 0
              ? ocrConfValues.reduce((a, b) => a + b, 0) / ocrConfValues.length
              : null;
          const mergedPd: PDFExtractionResponse = {
            ...firstPd,
            page_count: pdPayloads.reduce((sum, p) => sum + p.page_count, 0),
            ocr_used: pdPayloads.some((p) => p.ocr_used),
            ocr_available: pdPayloads.every((p) => p.ocr_available),
            needs_manual_verification: pdPayloads.some((p) => p.needs_manual_verification),
            mean_ocr_confidence: avgOcrConf,
            headers: mergedHeaders,
            rows: pdPayloads.flatMap((p) => p.rows),
            total_rows: pdPayloads.reduce((sum, p) => sum + p.total_rows, 0),
            warnings: Array.from(new Set(pdPayloads.flatMap((p) => p.warnings))),
            suggested_mapping: {
              utr_column:
                pdPayloads.find((p) => p.suggested_mapping.utr_column)?.suggested_mapping
                  .utr_column ?? null,
              amount_column:
                pdPayloads.find((p) => p.suggested_mapping.amount_column)?.suggested_mapping
                  .amount_column ?? null,
              date_column:
                pdPayloads.find((p) => p.suggested_mapping.date_column)?.suggested_mapping
                  .date_column ?? null,
              description_column:
                pdPayloads.find((p) => p.suggested_mapping.description_column)
                  ?.suggested_mapping.description_column ?? null,
            },
          };
          setPdfExtract(mergedPd);
          setPdfUtrCol(mergedPd.suggested_mapping.utr_column || '');
          setPdfAmountCol(mergedPd.suggested_mapping.amount_column || '');
          setPdfDateCol(mergedPd.suggested_mapping.date_column || '');
          setPdfDescCol(mergedPd.suggested_mapping.description_column || '');
        }
      } catch (err) {
        const msg = extractApiErrorMessage(err);
        setExtractError(msg);
        notify({ type: 'error', title: 'Extraction failed', message: msg });
      } finally {
        setExtracting(false);
      }
    },
    [excelFiles, forceOcr, notify, pdfFiles, selectedSheet]
  );

  const handleSheetChange = async (newSheet: string) => {
    setSelectedSheet(newSheet);
    await runExtraction({ sheetName: newSheet });
  };

  const handleExecuteReconciliation = async () => {
    const exIds = excelFiles
      .filter((f) => f.status === 'uploaded')
      .map((f) => f.uploadResponse?.file_id)
      .filter((id): id is string => Boolean(id));
    const pdIds = pdfFiles
      .filter((f) => f.status === 'uploaded')
      .map((f) => f.uploadResponse?.file_id)
      .filter((id): id is string => Boolean(id));
    if (exIds.length === 0 || pdIds.length === 0) return;

    setRunning(true);
    setRunError(null);
    try {
      const res = await runReconciliation({
        session_id: sessionId,
        excel_file_id: exIds[0],
        pdf_file_id: pdIds[0],
        excel_file_ids: exIds,
        pdf_file_ids: pdIds,
        job_name: jobName.trim() || null,
        excel_mapping: {
          sheet_name: selectedSheet || null,
          utr_column: excelUtrCol,
          amount_column: excelAmountCol,
          date_column: excelDateCol || null,
          description_column: excelDescCol || null,
        },
        pdf_mapping: {
          utr_column: pdfUtrCol,
          amount_column: pdfAmountCol,
          date_column: pdfDateCol || null,
          description_column: pdfDescCol || null,
        },
        amount_tolerance: amountTolerance || '0.00',
        case_sensitive_utr: caseSensitive,
        strip_separators: stripSeparators,
        detect_duplicates: detectDuplicates,
        aggregate_partial_payments: aggregatePartials,
        use_ocr: forceOcr,
        cleanup_source_files: cleanupSourceFiles,
      });

      if (res.data && res.data.summary) {
        setCompletedSession(res.data);
        setSessionId(res.data.session_id);
        setActiveStep(6);
        notify({
          type: 'success',
          title: 'Reconciliation completed',
          message: `${res.data.summary.matched_count} of ${res.data.summary.total_reconciled_groups} UTR groups matched.`,
        });
      }
    } catch (err) {
      const msg = extractApiErrorMessage(err);
      setRunError(msg);
      notify({ type: 'error', title: 'Reconciliation failed', message: msg });
    } finally {
      setRunning(false);
    }
  };

  const bothUploaded =
    excelFiles.some((f) => f.status === 'uploaded') &&
    pdfFiles.some((f) => f.status === 'uploaded') &&
    !excelFiles.some((f) => f.status === 'uploading') &&
    !pdfFiles.some((f) => f.status === 'uploading');
  const mappingValid = Boolean(
    excelUtrCol && excelAmountCol && pdfUtrCol && pdfAmountCol
  );
  const currentStepDef =
    WORKFLOW_STEPS.find((s) => s.id === activeStep) ?? WORKFLOW_STEPS[0];

  const handleNext = async () => {
    if (activeStep === 1) {
      if (!bothUploaded) return;
      setActiveStep(2);
      await runExtraction();
      return;
    }
    if (activeStep === 2) {
      if (!excelExtract || !pdfExtract) return;
      setActiveStep(3);
      return;
    }
    if (activeStep === 3) {
      if (!mappingValid) return;
      setActiveStep(4);
      return;
    }
    if (activeStep === 4) {
      setActiveStep(5);
      await handleExecuteReconciliation();
    }
  };

  const renderPreviewTable = (
    headers: string[],
    rows: Array<Record<string, unknown>>,
    emptyMsg: string
  ) => {
    if (headers.length === 0 || rows.length === 0) {
      return (
        <p className="rounded-md border border-dashed border-slate-300 bg-slate-50 px-4 py-6 text-center text-xs text-slate-600">
          {emptyMsg}
        </p>
      );
    }
    return (
      <div className="max-h-72 overflow-auto rounded-md border border-slate-200">
        <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
          <thead className="sticky top-0 bg-slate-50 font-semibold text-slate-700">
            <tr>
              {headers.map((h) => (
                <th key={h} className="whitespace-nowrap px-3 py-2">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white">
            {rows.slice(0, 10).map((row, idx) => (
              <tr key={idx}>
                {headers.map((h) => (
                  <td
                    key={h}
                    className="whitespace-nowrap px-3 py-1.5 font-mono text-[11px] text-slate-700"
                  >
                    {String(row[h] ?? '')}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  };

  if (loadingExisting) {
    return (
      <div className="flex min-h-[300px] items-center justify-center gap-2 text-sm text-slate-600">
        <Loader2 className="h-5 w-5 animate-spin text-blue-700" />
        Loading reconciliation session…
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="New Reconciliation"
        description="Upload Excel/CSV and Bank PDF files, verify extraction, map columns, and run exact Decimal reconciliation."
        badge={<Badge variant="info">Step {activeStep} of 6</Badge>}
        actions={
          completedSession && (
            <Link to="/reports">
              <Button variant="outline" size="sm">
                View All Reports
              </Button>
            </Link>
          )
        }
      />

      {/* Stepper */}
      <Card className="mb-6">
        <CardBody className="overflow-x-auto p-3">
          <ol className="flex min-w-[600px] items-center gap-1" aria-label="Workflow Steps">
            {WORKFLOW_STEPS.map((step) => {
              const isActive = step.id === activeStep;
              const isCompleted =
                (step.id === 1 && bothUploaded) ||
                (step.id === 2 && Boolean(excelExtract && pdfExtract)) ||
                (step.id === 3 && mappingValid) ||
                (step.id === 6 && Boolean(completedSession));

              return (
                <li key={step.id} className="flex-1">
                  <button
                    type="button"
                    disabled={step.id > activeStep && !isCompleted}
                    onClick={() => setActiveStep(step.id)}
                    className={cn(
                      'flex w-full flex-col items-center rounded-md px-2 py-2 text-center transition-colors disabled:cursor-not-allowed disabled:opacity-60',
                      isActive
                        ? 'bg-blue-50 text-blue-800 ring-1 ring-blue-200'
                        : 'text-slate-600 hover:bg-slate-50'
                    )}
                    aria-current={isActive ? 'step' : undefined}
                  >
                    <span
                      className={cn(
                        'flex h-6 w-6 items-center justify-center rounded-full text-[11px] font-semibold',
                        isActive
                          ? 'bg-blue-700 text-white'
                          : isCompleted
                            ? 'bg-emerald-600 text-white'
                            : 'bg-slate-200 text-slate-700'
                      )}
                    >
                      {isCompleted && !isActive ? '✓' : step.id}
                    </span>
                    <span className="mt-1 whitespace-nowrap text-[11px] font-medium">
                      {step.shortTitle}
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
        </CardBody>
      </Card>

      {/* Step Content */}
      {activeStep === 6 && completedSession?.summary ? (
        <ReconciliationResultsView
          sessionId={completedSession.session_id}
          summary={completedSession.summary}
          jobName={completedSession.job_name}
        />
      ) : (
        <Card>
          <CardHeader>
            <h2 className="text-base font-semibold text-navy-900">
              Step {currentStepDef.id}: {currentStepDef.title}
            </h2>
            <p className="mt-0.5 text-xs text-slate-600">
              {currentStepDef.description}
            </p>
          </CardHeader>

          <CardBody className="space-y-6">
            {/* STEP 1: FILE UPLOAD */}
            {activeStep === 1 && (
              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                <FileUploadCard
                  category="excel"
                  title="Upload Excel / CSV Ledger"
                  description="Drag and drop your payout sheet or settlement register."
                  acceptedExtensions={ALL_SUPPORTED_EXTENSIONS}
                  acceptAttr={ALL_SUPPORTED_ACCEPT}
                  maxSizeMb={capabilities?.max_upload_size_mb}
                  files={excelFiles}
                  onSelectFiles={(files) =>
                    void performBatchUpload(files, 'excel', setExcelFiles)
                  }
                  onRetry={(idx) => {
                    const target = excelFiles[idx];
                    if (target) {
                      void uploadSingleFile(target.file, 'excel', setExcelFiles);
                    }
                  }}
                  onRemove={(idx) =>
                    void handleRemoveFile(idx, excelFiles, setExcelFiles, () =>
                      setExcelExtract(null)
                    )
                  }
                />
                <FileUploadCard
                  category="pdf"
                  title="Upload Bank Statement PDF"
                  description="Upload a digital or scanned bank statement PDF."
                  acceptedExtensions={ALL_SUPPORTED_EXTENSIONS}
                  acceptAttr={ALL_SUPPORTED_ACCEPT}
                  maxSizeMb={capabilities?.max_upload_size_mb}
                  files={pdfFiles}
                  onSelectFiles={(files) =>
                    void performBatchUpload(files, 'pdf', setPdfFiles)
                  }
                  onRetry={(idx) => {
                    const target = pdfFiles[idx];
                    if (target) {
                      void uploadSingleFile(target.file, 'pdf', setPdfFiles);
                    }
                  }}
                  onRemove={(idx) =>
                    void handleRemoveFile(idx, pdfFiles, setPdfFiles, () =>
                      setPdfExtract(null)
                    )
                  }
                />
              </div>
            )}

            {/* STEP 2: FILE PREVIEW */}
            {activeStep === 2 && (
              <div className="space-y-6">
                {extracting ? (
                  <div className="flex items-center justify-center gap-2 py-14 text-sm text-slate-600">
                    <Loader2 className="h-5 w-5 animate-spin text-blue-700" />
                    Extracting Excel worksheets and Bank PDF pages…
                  </div>
                ) : extractError ? (
                  <div
                    role="alert"
                    className="flex flex-col gap-3 rounded-lg border border-red-200 bg-red-50 p-4 text-xs text-red-700 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="flex items-start gap-2">
                      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                      <span>{extractError}</span>
                    </div>
                    <Button size="sm" variant="outline" onClick={() => void runExtraction()}>
                      <RotateCcw className="h-3.5 w-3.5" />
                      Retry Extraction
                    </Button>
                  </div>
                ) : (
                  <>
                    {/* Excel Preview */}
                    <div className="space-y-3 rounded-lg border border-slate-200 p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <FileSpreadsheet className="h-4 w-4 text-blue-700" />
                          <h3 className="text-sm font-semibold text-navy-900">
                            Excel / CSV Preview ({excelExtract?.total_rows ?? 0} rows)
                          </h3>
                        </div>
                        {excelExtract && excelExtract.sheet_names.length > 1 && (
                          <div className="flex items-center gap-2 text-xs">
                            <label htmlFor="sheet-select" className="text-slate-600">
                              Worksheet:
                            </label>
                            <select
                              id="sheet-select"
                              value={selectedSheet}
                              onChange={(e) => void handleSheetChange(e.target.value)}
                              className="rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                            >
                              {excelExtract.sheet_names.map((sh) => (
                                <option key={sh} value={sh}>
                                  {sh}
                                </option>
                              ))}
                            </select>
                          </div>
                        )}
                      </div>
                      {excelExtract?.warnings.map((w) => (
                        <p
                          key={w}
                          className="rounded border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs text-amber-800"
                        >
                          {w}
                        </p>
                      ))}
                      {excelExtract &&
                        renderPreviewTable(
                          excelExtract.headers,
                          excelExtract.rows,
                          'No data rows found in the selected worksheet.'
                        )}
                    </div>

                    {/* PDF Preview */}
                    <div className="space-y-3 rounded-lg border border-slate-200 p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <FileText className="h-4 w-4 text-navy-800" />
                          <h3 className="text-sm font-semibold text-navy-900">
                            Bank PDF Preview ({pdfExtract?.page_count ?? 0} page(s),{' '}
                            {pdfExtract?.total_rows ?? 0} rows)
                          </h3>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          {pdfExtract && (
                            <Badge variant={pdfExtract.ocr_used ? 'warning' : 'info'}>
                              <ScanText className="h-3.5 w-3.5" />
                              {pdfExtract.extraction_method}
                              {pdfExtract.mean_ocr_confidence !== null
                                ? ` (${pdfExtract.mean_ocr_confidence.toFixed(1)}%)`
                                : ''}
                            </Badge>
                          )}
                          <label className="flex items-center gap-1.5 text-xs text-slate-600">
                            <input
                              type="checkbox"
                              checked={forceOcr}
                              onChange={(e) => {
                                const next = e.target.checked;
                                setForceOcr(next);
                                void runExtraction({ useOcr: next });
                              }}
                              className="h-3.5 w-3.5 rounded border-slate-300 text-blue-700"
                            />
                            Force OCR
                          </label>
                        </div>
                      </div>
                      {pdfExtract?.warnings.map((w) => (
                        <p
                          key={w}
                          className="rounded border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs text-amber-800"
                        >
                          {w}
                        </p>
                      ))}
                      {pdfExtract &&
                        renderPreviewTable(
                          pdfExtract.headers,
                          pdfExtract.rows,
                          'No structured table rows detected. Review the extracted text below.'
                        )}
                      {pdfExtract && pdfExtract.total_rows === 0 && pdfExtract.extracted_text && (
                        <pre className="max-h-48 overflow-auto rounded-md border border-slate-200 bg-slate-900 p-3 text-[11px] text-slate-100">
                          {pdfExtract.extracted_text}
                        </pre>
                      )}
                    </div>
                  </>
                )}
              </div>
            )}

            {/* STEP 3: COLUMN MAPPING */}
            {activeStep === 3 && (
              <div className="space-y-4">
                {!mappingValid && (
                  <div className="rounded-md border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
                    Select both <strong>UTR</strong> and <strong>Amount</strong> columns
                    for Excel and Bank PDF before continuing.
                  </div>
                )}

                <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                  {/* Excel mapping */}
                  <div className="space-y-3 rounded-lg border border-slate-200 p-4">
                    <h3 className="text-sm font-semibold text-navy-900">
                      Excel / CSV Mapping
                    </h3>
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      <div>
                        <label htmlFor="ex-utr" className="mb-1 block text-xs font-medium text-slate-700">
                          UTR Column <span className="text-red-600">*</span>
                        </label>
                        <select
                          id="ex-utr"
                          value={excelUtrCol}
                          onChange={(e) => setExcelUtrCol(e.target.value)}
                          className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-xs"
                        >
                          <option value="">-- Select column --</option>
                          {excelExtract?.headers.map((h) => (
                            <option key={h} value={h}>
                              {h}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label htmlFor="ex-amt" className="mb-1 block text-xs font-medium text-slate-700">
                          Amount Column <span className="text-red-600">*</span>
                        </label>
                        <select
                          id="ex-amt"
                          value={excelAmountCol}
                          onChange={(e) => setExcelAmountCol(e.target.value)}
                          className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-xs"
                        >
                          <option value="">-- Select column --</option>
                          {excelExtract?.headers.map((h) => (
                            <option key={h} value={h}>
                              {h}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label htmlFor="ex-date" className="mb-1 block text-xs font-medium text-slate-700">
                          Date Column (optional)
                        </label>
                        <select
                          id="ex-date"
                          value={excelDateCol}
                          onChange={(e) => setExcelDateCol(e.target.value)}
                          className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-xs"
                        >
                          <option value="">None</option>
                          {excelExtract?.headers.map((h) => (
                            <option key={h} value={h}>
                              {h}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label htmlFor="ex-desc" className="mb-1 block text-xs font-medium text-slate-700">
                          Narration (optional)
                        </label>
                        <select
                          id="ex-desc"
                          value={excelDescCol}
                          onChange={(e) => setExcelDescCol(e.target.value)}
                          className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-xs"
                        >
                          <option value="">None</option>
                          {excelExtract?.headers.map((h) => (
                            <option key={h} value={h}>
                              {h}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>
                  </div>

                  {/* PDF mapping */}
                  <div className="space-y-3 rounded-lg border border-slate-200 p-4">
                    <h3 className="text-sm font-semibold text-navy-900">
                      Bank PDF Mapping
                    </h3>
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      <div>
                        <label htmlFor="pdf-utr" className="mb-1 block text-xs font-medium text-slate-700">
                          UTR Column <span className="text-red-600">*</span>
                        </label>
                        <select
                          id="pdf-utr"
                          value={pdfUtrCol}
                          onChange={(e) => setPdfUtrCol(e.target.value)}
                          className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-xs"
                        >
                          <option value="">-- Select column --</option>
                          {pdfExtract?.headers.map((h) => (
                            <option key={h} value={h}>
                              {h}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label htmlFor="pdf-amt" className="mb-1 block text-xs font-medium text-slate-700">
                          Amount Column <span className="text-red-600">*</span>
                        </label>
                        <select
                          id="pdf-amt"
                          value={pdfAmountCol}
                          onChange={(e) => setPdfAmountCol(e.target.value)}
                          className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-xs"
                        >
                          <option value="">-- Select column --</option>
                          {pdfExtract?.headers.map((h) => (
                            <option key={h} value={h}>
                              {h}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label htmlFor="pdf-date" className="mb-1 block text-xs font-medium text-slate-700">
                          Date Column (optional)
                        </label>
                        <select
                          id="pdf-date"
                          value={pdfDateCol}
                          onChange={(e) => setPdfDateCol(e.target.value)}
                          className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-xs"
                        >
                          <option value="">None</option>
                          {pdfExtract?.headers.map((h) => (
                            <option key={h} value={h}>
                              {h}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label htmlFor="pdf-desc" className="mb-1 block text-xs font-medium text-slate-700">
                          Narration (optional)
                        </label>
                        <select
                          id="pdf-desc"
                          value={pdfDescCol}
                          onChange={(e) => setPdfDescCol(e.target.value)}
                          className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-xs"
                        >
                          <option value="">None</option>
                          {pdfExtract?.headers.map((h) => (
                            <option key={h} value={h}>
                              {h}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* STEP 4: CONFIGURATION */}
            {activeStep === 4 && (
              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                <div className="space-y-4">
                  <div>
                    <label htmlFor="job-name" className="mb-1 block text-xs font-semibold uppercase tracking-wider text-slate-600">
                      Reconciliation Name
                    </label>
                    <input
                      id="job-name"
                      type="text"
                      value={jobName}
                      onChange={(e) => setJobName(e.target.value)}
                      placeholder="e.g. December 2026 Payout Audit"
                      className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600"
                    />
                  </div>
                  <div>
                    <label htmlFor="tolerance-input" className="mb-1 block text-xs font-semibold uppercase tracking-wider text-slate-600">
                      Amount Tolerance ({preferences.currency})
                    </label>
                    <input
                      id="tolerance-input"
                      type="number"
                      min="0"
                      step="0.01"
                      value={amountTolerance}
                      onChange={(e) => setAmountTolerance(e.target.value)}
                      className="tabular-nums w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600"
                    />
                  </div>

                  <div className="space-y-2.5 rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs">
                    {[
                      {
                        checked: detectDuplicates,
                        onChange: setDetectDuplicates,
                        label: 'Detect duplicate UTRs independently in both files',
                      },
                      {
                        checked: aggregatePartials,
                        onChange: setAggregatePartials,
                        label: 'Aggregate partial payments sharing the same UTR',
                      },
                      {
                        checked: stripSeparators,
                        onChange: setStripSeparators,
                        label: 'Strip spaces and hyphens during UTR normalization',
                      },
                      {
                        checked: caseSensitive,
                        onChange: setCaseSensitive,
                        label: 'Case-sensitive UTR comparison',
                      },
                      {
                        checked: cleanupSourceFiles,
                        onChange: setCleanupSourceFiles,
                        label: 'Delete temporary source files immediately after completion',
                      },
                    ].map((opt) => (
                      <label key={opt.label} className="flex cursor-pointer items-center gap-2">
                        <input
                          type="checkbox"
                          checked={opt.checked}
                          onChange={(e) => opt.onChange(e.target.checked)}
                          className="h-4 w-4 rounded border-slate-300 text-blue-700"
                        />
                        <span className="font-medium text-slate-800">{opt.label}</span>
                      </label>
                    ))}
                  </div>
                </div>

                {/* Final Review Summary */}
                <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-4 text-xs">
                  <h3 className="mb-3 text-sm font-semibold text-navy-900">
                    Final Review
                  </h3>
                  <dl className="space-y-2">
                    <div className="flex justify-between gap-2 border-b border-slate-200 pb-1.5">
                      <dt className="text-slate-500">Excel File(s)</dt>
                      <dd className="text-right font-medium text-navy-900">
                        {excelFiles
                          .filter((f) => f.status === 'uploaded')
                          .map((f) => f.uploadResponse?.sanitized_filename || f.file.name)
                          .join(', ')}{' '}
                        ({selectedSheet})
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2 border-b border-slate-200 pb-1.5">
                      <dt className="text-slate-500">Excel Mapping</dt>
                      <dd className="font-mono text-navy-900">
                        {excelUtrCol} / {excelAmountCol}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2 border-b border-slate-200 pb-1.5">
                      <dt className="text-slate-500">PDF File(s)</dt>
                      <dd className="text-right font-medium text-navy-900">
                        {pdfFiles
                          .filter((f) => f.status === 'uploaded')
                          .map((f) => f.uploadResponse?.sanitized_filename || f.file.name)
                          .join(', ')}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2 border-b border-slate-200 pb-1.5">
                      <dt className="text-slate-500">PDF Mapping</dt>
                      <dd className="font-mono text-navy-900">
                        {pdfUtrCol} / {pdfAmountCol}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2 border-b border-slate-200 pb-1.5">
                      <dt className="text-slate-500">Currency Display</dt>
                      <dd className="font-medium text-navy-900">{preferences.currency}</dd>
                    </div>
                    <div className="flex justify-between gap-2">
                      <dt className="text-slate-500">Partial Payments</dt>
                      <dd className="font-medium text-navy-900">
                        {aggregatePartials ? 'Aggregated by UTR' : 'Manual Review'}
                      </dd>
                    </div>
                  </dl>
                </div>
              </div>
            )}

            {/* STEP 5: EXECUTION */}
            {activeStep === 5 && (
              <div className="flex flex-col items-center justify-center py-12 text-center">
                {running ? (
                  <>
                    <Loader2 className="mb-3 h-10 w-10 animate-spin text-blue-700" />
                    <h3 className="text-base font-semibold text-navy-900">
                      Running Financial Reconciliation…
                    </h3>
                    <p className="mt-1 max-w-md text-xs text-slate-600">
                      The FastAPI backend is parsing your files, normalizing UTRs and
                      Decimal amounts, checking duplicates, and calculating variances.
                    </p>
                  </>
                ) : runError ? (
                  <div className="max-w-md space-y-3 rounded-lg border border-red-200 bg-red-50 p-5 text-red-800">
                    <AlertCircle className="mx-auto h-8 w-8 text-red-600" />
                    <h3 className="text-sm font-semibold">Reconciliation Failed</h3>
                    <p className="text-xs">{runError}</p>
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={() => void handleExecuteReconciliation()}
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Retry Reconciliation
                    </Button>
                  </div>
                ) : (
                  <>
                    <CheckCircle2 className="mb-3 h-10 w-10 text-emerald-600" />
                    <p className="text-sm font-medium text-slate-800">
                      Ready to execute reconciliation.
                    </p>
                    <Button
                      variant="primary"
                      className="mt-4"
                      onClick={() => void handleExecuteReconciliation()}
                    >
                      <PlayCircle className="h-4 w-4" />
                      Run Reconciliation
                    </Button>
                  </>
                )}
              </div>
            )}
          </CardBody>

          {/* Footer navigation */}
          <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50/70 px-5 py-3.5">
            <Button
              variant="outline"
              size="sm"
              disabled={activeStep === 1 || running}
              onClick={() => setActiveStep((p) => Math.max(1, p - 1))}
            >
              <ChevronLeft className="h-4 w-4" />
              Back
            </Button>

            {activeStep < 5 && (
              <Button
                variant="primary"
                size="sm"
                disabled={
                  (activeStep === 1 && !bothUploaded) ||
                  (activeStep === 2 && (extracting || !excelExtract || !pdfExtract)) ||
                  (activeStep === 3 && !mappingValid) ||
                  running
                }
                onClick={() => void handleNext()}
              >
                {activeStep === 4 ? (
                  <>
                    <PlayCircle className="h-4 w-4" />
                    Run Reconciliation
                  </>
                ) : (
                  <>
                    Continue
                    <ChevronRight className="h-4 w-4" />
                  </>
                )}
              </Button>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}
