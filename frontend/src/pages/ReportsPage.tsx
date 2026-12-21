import { useCallback, useEffect, useState } from 'react';
import { FileBarChart2, Download, AlertCircle, RefreshCw } from 'lucide-react';
import { PageHeader } from '@/components/common/PageHeader';
import { Card, CardBody, CardHeader } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { EmptyState } from '@/components/common/EmptyState';
import { useToast } from '@/context/ToastContext';
import {
  downloadReportFile,
  fetchReconciliationHistory,
  fetchReportsList,
  generateReport,
} from '@/services/reconciliationApi';
import { extractApiErrorMessage } from '@/services/apiClient';
import type {
  ReconciliationHistoryItem,
  ReportFormat,
  ReportMetadata,
  ReportScope,
} from '@/types/api';
import { formatBytes, formatDateTime } from '@/utils/format';

export function ReportsPage() {
  const { notify } = useToast();
  const [sessions, setSessions] = useState<ReconciliationHistoryItem[]>([]);
  const [reports, setReports] = useState<ReportMetadata[]>([]);
  const [selectedJobId, setSelectedJobId] = useState('');
  const [format, setFormat] = useState<ReportFormat>('xlsx');
  const [scope, setScope] = useState<ReportScope>('all');
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async (signal?: AbortSignal) => {
    setError(null);
    try {
      const [histRes, repRes] = await Promise.all([
        fetchReconciliationHistory(signal),
        fetchReportsList(signal),
      ]);
      const completed = (histRes.data?.items ?? []).filter(
        (h) => h.status === 'completed'
      );
      setSessions(completed);
      setReports(repRes.data?.items ?? []);
      setSelectedJobId((prev) => prev || completed[0]?.job_id || '');
    } catch (err) {
      if (signal?.aborted) return;
      setError(extractApiErrorMessage(err));
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadAll(controller.signal);
    return () => controller.abort();
  }, [loadAll]);

  const handleGenerate = async () => {
    if (!selectedJobId) return;
    setGenerating(true);
    try {
      const res = await generateReport(selectedJobId, {
        format,
        scope,
        include_summary_sheet: true,
      });
      if (res.data) {
        notify({
          type: 'success',
          title: 'Report generated',
          message: res.data.filename,
        });
        await downloadReportFile(res.data);
        await loadAll();
      }
    } catch (err) {
      notify({
        type: 'error',
        title: 'Report generation failed',
        message: extractApiErrorMessage(err),
      });
    } finally {
      setGenerating(false);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Reports"
        description="Generate and download Excel, CSV, or PDF reconciliation reports from completed sessions."
        actions={
          <Button variant="outline" size="sm" onClick={() => void loadAll()}>
            <RefreshCw className="h-4 w-4" />
            Refresh
          </Button>
        }
      />

      {error && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700"
        >
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Generate Report Panel */}
      <Card>
        <CardHeader>
          <h2 className="text-sm font-semibold text-navy-900">
            Generate New Report
          </h2>
          <p className="text-xs text-slate-500">
            Select a completed reconciliation session, report scope, and export format.
          </p>
        </CardHeader>
        <CardBody>
          {sessions.length === 0 ? (
            <p className="text-xs text-slate-600">
              No completed reconciliation sessions are currently available. Run a
              reconciliation first to generate downloadable reports.
            </p>
          ) : (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
              <div className="sm:col-span-2">
                <label htmlFor="report-session" className="mb-1 block text-xs font-medium text-slate-700">
                  Reconciliation Session
                </label>
                <select
                  id="report-session"
                  value={selectedJobId}
                  onChange={(e) => setSelectedJobId(e.target.value)}
                  className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-xs"
                >
                  {sessions.map((s) => (
                    <option key={s.job_id} value={s.job_id}>
                      {s.job_name} ({s.matched_count}/{s.total_records} matched)
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="report-scope" className="mb-1 block text-xs font-medium text-slate-700">
                  Scope
                </label>
                <select
                  id="report-scope"
                  value={scope}
                  onChange={(e) => setScope(e.target.value as ReportScope)}
                  className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-xs"
                >
                  <option value="all">Full Reconciliation</option>
                  <option value="summary">Executive Summary</option>
                  <option value="discrepancies">Discrepancies Only</option>
                  <option value="missing">Missing Transactions</option>
                  <option value="duplicates">Duplicate UTRs</option>
                </select>
              </div>
              <div>
                <label htmlFor="report-format" className="mb-1 block text-xs font-medium text-slate-700">
                  Format
                </label>
                <select
                  id="report-format"
                  value={format}
                  onChange={(e) => setFormat(e.target.value as ReportFormat)}
                  className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-xs"
                >
                  <option value="xlsx">Excel (.xlsx)</option>
                  <option value="csv">CSV (.csv)</option>
                  <option value="pdf">PDF Summary (.pdf)</option>
                </select>
              </div>
              <div className="sm:col-span-4">
                <Button
                  variant="primary"
                  size="sm"
                  disabled={generating || !selectedJobId}
                  onClick={() => void handleGenerate()}
                >
                  <Download className="h-4 w-4" />
                  {generating ? 'Generating…' : 'Generate & Download'}
                </Button>
              </div>
            </div>
          )}
        </CardBody>
      </Card>

      {/* Generated Reports Table */}
      <Card>
        <CardHeader>
          <h2 className="text-sm font-semibold text-navy-900">
            Generated Reports ({reports.length})
          </h2>
        </CardHeader>
        <CardBody className="p-0">
          {reports.length === 0 ? (
            <div className="p-6">
              <EmptyState
                icon={FileBarChart2}
                title="No reports generated yet"
                description="Use the form above or export directly from a reconciliation results page to create XLSX, CSV, or PDF audit packages."
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-600">
                  <tr>
                    <th className="px-4 py-3">Filename</th>
                    <th className="px-4 py-3">Scope</th>
                    <th className="px-4 py-3">Format</th>
                    <th className="px-4 py-3 text-right">Size</th>
                    <th className="px-4 py-3">Generated At</th>
                    <th className="px-4 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {reports.map((rep) => (
                    <tr key={rep.report_id} className="hover:bg-slate-50/80">
                      <td className="px-4 py-3 font-mono text-navy-900">
                        {rep.filename}
                      </td>
                      <td className="px-4 py-3 capitalize text-slate-600">
                        {rep.scope}
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant="info">{rep.format.toUpperCase()}</Badge>
                      </td>
                      <td className="tabular-nums px-4 py-3 text-right text-slate-600">
                        {formatBytes(rep.size_bytes)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-slate-600">
                        {formatDateTime(rep.generated_at)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => void downloadReportFile(rep)}
                        >
                          <Download className="h-3.5 w-3.5" />
                          Download
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardBody>
      </Card>
    </div>
  );
}
