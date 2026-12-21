import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  History,
  FilePlus2,
  AlertCircle,
  Search,
  Trash2,
  Download,
  ExternalLink,
} from 'lucide-react';
import { PageHeader } from '@/components/common/PageHeader';
import { Card, CardBody, CardHeader } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/common/EmptyState';
import { ConfirmDialog } from '@/components/common/ConfirmDialog';
import { SessionStatusBadge } from '@/components/common/StatusBadge';
import { useToast } from '@/context/ToastContext';
import {
  deleteReconciliationSession,
  downloadReportFile,
  fetchReconciliationHistory,
  generateReport,
} from '@/services/reconciliationApi';
import { extractApiErrorMessage } from '@/services/apiClient';
import type { ReconciliationHistoryItem } from '@/types/api';
import { formatDateTime } from '@/utils/format';

export function HistoryPage() {
  const { notify } = useToast();
  const [items, setItems] = useState<ReconciliationHistoryItem[]>([]);
  const [persistenceEnabled, setPersistenceEnabled] = useState(false);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ReconciliationHistoryItem | null>(
    null
  );
  const [deleting, setDeleting] = useState(false);

  const loadHistory = useCallback(async (signal?: AbortSignal) => {
    setError(null);
    try {
      const res = await fetchReconciliationHistory(signal);
      setItems(res.data?.items ?? []);
      setPersistenceEnabled(Boolean(res.data?.persistence_enabled));
    } catch (err) {
      if (signal?.aborted) return;
      setError(extractApiErrorMessage(err));
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadHistory(controller.signal);
    return () => controller.abort();
  }, [loadHistory]);

  const filtered = useMemo(() => {
    return items.filter((item) => {
      if (statusFilter && item.status !== statusFilter) return false;
      if (search.trim()) {
        const needle = search.trim().toLowerCase();
        const hay = `${item.job_id} ${item.job_name} ${item.excel_filename ?? ''} ${item.pdf_filename ?? ''}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });
  }, [items, search, statusFilter]);

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await deleteReconciliationSession(deleteTarget.job_id);
      notify({
        type: 'success',
        title: 'Session deleted',
        message: `Removed ${deleteTarget.job_name} and purged temporary files.`,
      });
      setDeleteTarget(null);
      await loadHistory();
    } catch (err) {
      notify({
        type: 'error',
        title: 'Delete failed',
        message: extractApiErrorMessage(err),
      });
    } finally {
      setDeleting(false);
    }
  };

  const handleQuickDownload = async (item: ReconciliationHistoryItem) => {
    try {
      const gen = await generateReport(item.job_id, {
        format: 'xlsx',
        scope: 'all',
        include_summary_sheet: true,
        report_title: item.job_name,
      });
      if (gen.data) {
        await downloadReportFile(gen.data);
        notify({
          type: 'success',
          title: 'Report downloaded',
          message: gen.data.filename,
        });
      }
    } catch (err) {
      notify({
        type: 'error',
        title: 'Download failed',
        message: extractApiErrorMessage(err),
      });
    }
  };

  return (
    <div>
      <PageHeader
        title="Reconciliation History"
        description="Browse active reconciliation sessions, reopen results, export reports, or delete session data."
        actions={
          <Link to="/reconciliations/new">
            <Button variant="primary" size="md">
              <FilePlus2 className="h-4 w-4" />
              New Reconciliation
            </Button>
          </Link>
        }
      />

      {!persistenceEnabled && (
        <div className="mb-4 rounded-md border border-blue-100 bg-blue-50/70 px-4 py-2.5 text-xs text-blue-900">
          <strong>Ephemeral Session Mode:</strong> Reconciliation history is stored
          in memory for security and is cleared when the backend server restarts.
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="mb-4 flex items-center gap-2 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700"
        >
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <Card>
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="relative flex-1 sm:max-w-xs">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search name, ID, or filename…"
              aria-label="Search reconciliation history"
              className="h-9 w-full rounded-md border border-slate-300 bg-white pl-9 pr-3 text-xs"
            />
          </div>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter by status"
            className="h-9 rounded-md border border-slate-300 bg-white px-3 text-xs"
          >
            <option value="">All Statuses</option>
            <option value="completed">Completed</option>
            <option value="files_uploaded">Files Ready</option>
            <option value="created">Draft</option>
          </select>
        </CardHeader>

        <CardBody className="p-0">
          {filtered.length === 0 ? (
            <div className="p-6">
              <EmptyState
                icon={History}
                title="No reconciliation history found"
                description="Run a reconciliation to view it here, reopen its results, or download XLSX/CSV/PDF audit reports."
                action={
                  <Link to="/reconciliations/new">
                    <Button variant="outline" size="sm">
                      Open Reconciliation Workflow
                    </Button>
                  </Link>
                }
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-600">
                  <tr>
                    <th className="px-4 py-3">Name</th>
                    <th className="px-4 py-3">Files</th>
                    <th className="px-4 py-3">Date</th>
                    <th className="px-3 py-3 text-right">Matched</th>
                    <th className="px-3 py-3 text-right">Mismatch</th>
                    <th className="px-3 py-3 text-right">Missing</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {filtered.map((item) => (
                    <tr key={item.job_id} className="hover:bg-slate-50/80">
                      <td className="px-4 py-3">
                        <p className="font-semibold text-navy-900">{item.job_name}</p>
                        <p className="font-mono text-[11px] text-slate-500">
                          {item.job_id.slice(0, 12)}
                        </p>
                      </td>
                      <td className="px-4 py-3 text-slate-600">
                        <div>{item.excel_filename || '—'}</div>
                        <div className="text-[11px] text-slate-500">
                          {item.pdf_filename || '—'}
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-slate-600">
                        {formatDateTime(item.created_at)}
                      </td>
                      <td className="tabular-nums px-3 py-3 text-right font-medium text-emerald-700">
                        {item.matched_count}
                      </td>
                      <td className="tabular-nums px-3 py-3 text-right font-medium text-red-700">
                        {item.mismatched_count}
                      </td>
                      <td className="tabular-nums px-3 py-3 text-right font-medium text-amber-700">
                        {item.missing_count}
                      </td>
                      <td className="px-4 py-3">
                        <SessionStatusBadge status={item.status} />
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-1">
                          {item.status === 'completed' && (
                            <>
                              <Link to={`/reconciliations/${item.job_id}`}>
                                <Button variant="ghost" size="sm" aria-label="Open results">
                                  <ExternalLink className="h-3.5 w-3.5" />
                                </Button>
                              </Link>
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => void handleQuickDownload(item)}
                                aria-label="Download XLSX report"
                              >
                                <Download className="h-3.5 w-3.5" />
                              </Button>
                            </>
                          )}
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setDeleteTarget(item)}
                            aria-label="Delete session"
                          >
                            <Trash2 className="h-3.5 w-3.5 text-red-600" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardBody>
      </Card>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete reconciliation session?"
        description={`This permanently removes "${deleteTarget?.job_name}" and purges any temporary uploaded files associated with this session.`}
        confirmLabel="Delete Session"
        destructive
        loading={deleting}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void handleConfirmDelete()}
      />
    </div>
  );
}
