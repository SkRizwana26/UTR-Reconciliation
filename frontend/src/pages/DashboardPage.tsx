import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  FilePlus2,
  CheckCircle2,
  AlertTriangle,
  Layers,
  RefreshCw,
  ArrowRight,
  AlertCircle,
  XCircle,
  FileSearch,
} from 'lucide-react';
import { PageHeader } from '@/components/common/PageHeader';
import { Card, CardBody, CardHeader } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { EmptyState } from '@/components/common/EmptyState';
import { SessionStatusBadge } from '@/components/common/StatusBadge';
import { MetricCard } from '@/features/dashboard/MetricCard';
import {
  ReconciliationBreakdownChart,
  type BreakdownDatum,
} from '@/features/dashboard/ReconciliationBreakdownChart';
import { usePreferences } from '@/context/PreferencesContext';
import { useSystemStatus } from '@/hooks/useSystemStatus';
import { fetchReconciliationHistory } from '@/services/reconciliationApi';
import type { ReconciliationHistoryItem } from '@/types/api';
import { formatCurrency, formatDateTime } from '@/utils/format';

export function DashboardPage() {
  const { preferences } = usePreferences();
  const { health, capabilities, loading, error, refresh } = useSystemStatus();
  const [history, setHistory] = useState<ReconciliationHistoryItem[]>([]);

  const loadHistory = useCallback(async (signal?: AbortSignal) => {
    try {
      const res = await fetchReconciliationHistory(signal);
      setHistory(res.data?.items ?? []);
    } catch {
      if (!signal?.aborted) setHistory([]);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadHistory(controller.signal);
    return () => controller.abort();
  }, [loadHistory]);

  const stats = useMemo(() => {
    const completed = history.filter((h) => h.status === 'completed');
    const totalTx = completed.reduce((acc, h) => acc + h.total_records, 0);
    const matched = completed.reduce((acc, h) => acc + h.matched_count, 0);
    const mismatched = completed.reduce((acc, h) => acc + h.mismatched_count, 0);
    const missing = completed.reduce((acc, h) => acc + h.missing_count, 0);
    const toPaise = (v?: string) => Math.round(Number(v || 0) * 100) || 0;
    const mismatchPaise = completed.reduce(
      (acc, h) => acc + toPaise(h.mismatch_discrepancy_amount),
      0
    );
    const missingPaise = completed.reduce(
      (acc, h) => acc + toPaise(h.missing_discrepancy_amount),
      0
    );
    const totalDiscPaise = completed.reduce(
      (acc, h) => acc + toPaise(h.total_absolute_discrepancy),
      0
    );

    const chartData: BreakdownDatum[] =
      totalTx === 0
        ? []
        : [
            { category: 'Matched', count: matched, color: '#059669' },
            { category: 'Mismatch', count: mismatched, color: '#DC2626' },
            { category: 'Missing', count: missing, color: '#D97706' },
          ];

    return {
      totalRuns: history.length,
      totalTx,
      matched,
      mismatched,
      missing,
      mismatchDiscAmt: (mismatchPaise / 100).toFixed(2),
      missingDiscAmt: (missingPaise / 100).toFixed(2),
      totalDiscAmt: (totalDiscPaise / 100).toFixed(2),
      chartData,
    };
  }, [history]);

  return (
    <div>
      <PageHeader
        title="Dashboard"
        description="Live reconciliation metrics, status distribution, recent sessions, and system readiness."
        actions={
          <>
            <Button
              variant="outline"
              size="md"
              onClick={() => {
                void refresh();
                void loadHistory();
              }}
              disabled={loading}
            >
              <RefreshCw
                className={loading ? 'h-4 w-4 animate-spin' : 'h-4 w-4'}
              />
              Refresh
            </Button>
            <Link to="/reconciliations/new">
              <Button variant="primary" size="md">
                <FilePlus2 className="h-4 w-4" />
                New Reconciliation
              </Button>
            </Link>
          </>
        }
      />

      {error && (
        <div
          role="alert"
          className="mb-6 flex flex-col gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-start gap-2.5">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <div>
              <p className="font-semibold">Backend API not reachable</p>
              <p className="text-xs text-red-700">{error}</p>
            </div>
          </div>
          <Link to="/help" className="text-xs font-semibold underline">
            Startup instructions
          </Link>
        </div>
      )}

      {/* 6 Summary Cards connected to real backend history */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <MetricCard
          label="Total Reconciliations"
          value={String(stats.totalRuns)}
          helper={
            stats.totalRuns === 0
              ? 'No active sessions yet'
              : 'Active ephemeral sessions'
          }
          icon={Layers}
        />
        <MetricCard
          label="Total Transactions"
          value={String(stats.totalTx)}
          helper="Distinct UTR groups reconciled"
          icon={FileSearch}
        />
        <MetricCard
          label="Matched Transactions"
          value={String(stats.matched)}
          helper="Exact UTR & amount matches"
          icon={CheckCircle2}
          tone="success"
        />
        <MetricCard
          label="Amount Mismatches"
          value={String(stats.mismatched)}
          helper="UTRs with differing amounts"
          icon={XCircle}
          tone="danger"
        />
        <MetricCard
          label="Missing Transactions"
          value={String(stats.missing)}
          helper="Only in Excel or only in PDF"
          icon={AlertTriangle}
          tone="warning"
        />
        <MetricCard
          label="Total Discrepancy Amount"
          value={
            stats.totalTx === 0
              ? formatCurrency('0.00', preferences.currency)
              : formatCurrency(stats.totalDiscAmt, preferences.currency)
          }
          helper={
            Number(stats.totalDiscAmt) > 0
              ? `Mismatch ${formatCurrency(stats.mismatchDiscAmt, preferences.currency)} + Missing ${formatCurrency(stats.missingDiscAmt, preferences.currency)}`
              : 'Mismatches + missing amounts'
          }
          icon={AlertTriangle}
          tone={Number(stats.totalDiscAmt) > 0 ? 'danger' : 'default'}
        />
      </div>

      {/* Distribution chart + System Health */}
      <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-navy-900">
                Reconciliation Status Distribution
              </h2>
              <p className="text-xs text-slate-500">
                Live breakdown from completed reconciliation sessions.
              </p>
            </div>
            <Badge variant={stats.totalTx > 0 ? 'success' : 'neutral'}>
              {stats.totalTx > 0 ? 'Live Data' : 'No Data Yet'}
            </Badge>
          </CardHeader>
          <CardBody>
            <ReconciliationBreakdownChart data={stats.chartData} />
          </CardBody>
        </Card>

        <Card>
          <CardHeader className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-navy-900">System Health</h2>
            {loading ? (
              <Badge variant="neutral">Checking…</Badge>
            ) : error ? (
              <Badge variant="danger">Offline</Badge>
            ) : (
              <Badge variant="success">Healthy</Badge>
            )}
          </CardHeader>
          <CardBody className="space-y-3 text-sm">
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <span className="text-slate-600">API Version</span>
              <span className="font-mono text-xs font-medium text-navy-900">
                {health ? `v${health.version}` : '—'}
              </span>
            </div>
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <span className="text-slate-600">Upload Limit</span>
              <span className="tabular-nums font-medium text-navy-900">
                {capabilities ? `${capabilities.max_upload_size_mb} MB` : '25 MB'}
              </span>
            </div>
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <span className="text-slate-600">Permanent Storage</span>
              <Badge variant="success">
                {health?.persistent_storage_enabled ? 'Enabled' : 'Disabled'}
              </Badge>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-600">Tesseract OCR</span>
              {loading ? (
                <Badge variant="neutral">Checking…</Badge>
              ) : health?.tesseract_ocr.available ? (
                <Badge variant="success">Detected</Badge>
              ) : (
                <Badge variant="warning">Not Installed</Badge>
              )}
            </div>
            {health && !health.tesseract_ocr.available && (
              <p className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                Install Tesseract OCR externally for scanned PDF statements. See{' '}
                <Link to="/help" className="font-semibold underline">
                  Help &amp; Support
                </Link>
                .
              </p>
            )}
          </CardBody>
        </Card>
      </div>

      {/* Recent Reconciliations Table */}
      <Card className="mt-6">
        <CardHeader className="flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-navy-900">
              Recent Reconciliations
            </h2>
            <p className="text-xs text-slate-500">
              Active sessions held ephemerally in the current backend process.
            </p>
          </div>
          <Link
            to="/history"
            className="inline-flex items-center gap-1 text-xs font-semibold text-blue-700 hover:underline"
          >
            View All
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </CardHeader>
        <CardBody className="p-0">
          {history.length === 0 ? (
            <div className="p-6">
              <EmptyState
                icon={Layers}
                title="No reconciliations yet"
                description="Upload an Excel/CSV ledger and a Bank PDF statement to run your first UTR reconciliation. Real metrics will appear here automatically."
                action={
                  <Link to="/reconciliations/new">
                    <Button variant="primary" size="sm">
                      <FilePlus2 className="h-4 w-4" />
                      Start First Reconciliation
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
                    <th className="px-4 py-3">ID</th>
                    <th className="px-4 py-3">Excel File</th>
                    <th className="px-4 py-3">PDF File</th>
                    <th className="px-4 py-3">Date</th>
                    <th className="px-3 py-3 text-right">Total</th>
                    <th className="px-3 py-3 text-right">Matched</th>
                    <th className="px-3 py-3 text-right">Mismatch</th>
                    <th className="px-3 py-3 text-right">Missing</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {history.slice(0, 5).map((item) => (
                    <tr key={item.job_id} className="hover:bg-slate-50/80">
                      <td className="px-4 py-3 font-mono text-navy-900">
                        {item.job_id.slice(0, 8)}
                      </td>
                      <td className="px-4 py-3 text-slate-700">
                        {item.excel_filename || '—'}
                      </td>
                      <td className="px-4 py-3 text-slate-700">
                        {item.pdf_filename || '—'}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-slate-600">
                        {formatDateTime(item.created_at)}
                      </td>
                      <td className="tabular-nums px-3 py-3 text-right font-medium">
                        {item.total_records}
                      </td>
                      <td className="tabular-nums px-3 py-3 text-right text-emerald-700">
                        {item.matched_count}
                      </td>
                      <td className="tabular-nums px-3 py-3 text-right text-red-700">
                        {item.mismatched_count}
                      </td>
                      <td className="tabular-nums px-3 py-3 text-right text-amber-700">
                        {item.missing_count}
                      </td>
                      <td className="px-4 py-3">
                        <SessionStatusBadge status={item.status} />
                      </td>
                      <td className="px-4 py-3 text-right">
                        {item.status === 'completed' ? (
                          <Link
                            to={`/reconciliations/${item.job_id}`}
                            className="font-semibold text-blue-700 hover:underline"
                          >
                            Open
                          </Link>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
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
