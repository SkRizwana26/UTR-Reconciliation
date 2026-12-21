import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  Database,
  RefreshCw,
  Search,
  Trash2,
} from 'lucide-react';
import { PageHeader } from '@/components/common/PageHeader';
import { Card, CardBody, CardHeader } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/common/EmptyState';
import { ConfirmDialog } from '@/components/common/ConfirmDialog';
import { useToast } from '@/context/ToastContext';
import {
  deleteMismatchedUtr,
  fetchMismatchedUtrs,
  fetchMismatchedUtrsCount,
} from '@/services/reconciliationApi';
import { extractApiErrorMessage } from '@/services/apiClient';
import type { MismatchedUtrItem } from '@/types/api';

function formatDifference(value: string | null | undefined): string {
  if (value === null || value === undefined || value.trim() === '') return 'N/A';
  const raw = value.trim();
  const num = Number(raw);
  if (Number.isNaN(num)) return raw;
  const absFormatted = new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Math.abs(num));
  if (num < 0) return `-${absFormatted}`;
  if (num > 0) return `+${absFormatted}`;
  return absFormatted;
}

export function MismatchedUtrsPage() {
  const { notify } = useToast();
  const [items, setItems] = useState<MismatchedUtrItem[]>([]);
  const [totalCount, setTotalCount] = useState<number | null>(null);
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);

  const loadData = useCallback(
    async (query: string, signal?: AbortSignal) => {
      setLoading(true);
      setError(null);
      try {
        const [listRes, countRes] = await Promise.all([
          fetchMismatchedUtrs(query, signal),
          fetchMismatchedUtrsCount(signal),
        ]);
        setItems(listRes.data?.items ?? []);
        setTotalCount(countRes.data?.count ?? listRes.data?.total ?? 0);
      } catch (err) {
        if (signal?.aborted) return;
        setItems([]);
        setTotalCount(null);
        setError(extractApiErrorMessage(err));
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    []
  );

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void loadData(search, controller.signal);
    }, 200);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [loadData, search]);

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await deleteMismatchedUtr(deleteTarget);
      notify({
        type: 'success',
        title: 'UTR deleted',
        message: `Removed ${deleteTarget} from permanent storage.`,
      });
      setDeleteTarget(null);
      await loadData(search);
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

  return (
    <div className="space-y-6">
      <PageHeader
        title="Permanent Mismatch UTRs"
        description="UTR numbers with AMOUNT MISMATCH or MISSING status stored permanently in Neon PostgreSQL. Zero transaction amounts or financial details are stored."
        actions={
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void loadData(search)}
            disabled={loading}
          >
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </Button>
        }
      />

      {/* Summary & Search bar */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Card className="sm:col-span-1">
          <CardBody className="flex items-center gap-3 py-4">
            <div className="flex h-10 w-10 items-center justify-center rounded-md bg-blue-50 text-blue-700">
              <Database className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Total Unique Mismatched UTRs
              </p>
              <p className="text-2xl font-semibold text-navy-900 tabular-nums">
                {totalCount === null ? '—' : totalCount.toLocaleString()}
              </p>
            </div>
          </CardBody>
        </Card>

        <Card className="sm:col-span-2">
          <CardBody className="flex h-full items-center py-4">
            <div className="relative w-full">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
                aria-hidden="true"
              />
              <input
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search by UTR number…"
                aria-label="Search by UTR number"
                className="w-full rounded-md border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-navy-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
              />
            </div>
          </CardBody>
        </Card>
      </div>

      {/* Error Banner */}
      {error && (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
        >
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-red-600" />
          <div>
            <p className="font-medium">Unable to load mismatched UTRs</p>
            <p className="mt-0.5 text-red-700">{error}</p>
          </div>
        </div>
      )}

      {/* Simple 2-column Table + Action */}
      <Card>
        <CardHeader>
          <h2 className="text-sm font-semibold text-navy-900">
            Stored Mismatched UTR Numbers
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Contains only unique normalized UTR identifiers — no amounts, files, or customer records.
          </p>
        </CardHeader>
        <CardBody className="p-0">
          {loading ? (
            <div className="px-6 py-10 text-center text-sm text-slate-500">
              Loading stored UTR numbers…
            </div>
          ) : error ? (
            <div className="px-6 py-10 text-center text-sm text-slate-500">
              Configure <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs">DATABASE_URL</code> in{' '}
              <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs">backend/.env</code> and click Refresh.
            </div>
          ) : items.length === 0 ? (
            <div className="p-6">
              <EmptyState
                icon={Database}
                title={
                  search.trim()
                    ? 'No matching UTR numbers found'
                    : 'No mismatched UTRs stored yet'
                }
                description={
                  search.trim()
                    ? 'Try clearing your search filter to view all stored mismatched UTR numbers.'
                    : 'When a reconciliation identifies an AMOUNT MISMATCH, only its normalized UTR number will be saved here permanently.'
                }
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
                <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-600">
                  <tr>
                    <th scope="col" className="px-6 py-3">
                      UTR Number
                    </th>
                    <th scope="col" className="px-6 py-3">
                      Transaction Date
                    </th>
                    <th scope="col" className="px-6 py-3 text-right">
                      Amount Difference
                    </th>
                    <th scope="col" className="w-28 px-6 py-3 text-right">
                      Action
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {items.map((item) => {
                    const diffNum =
                      item.amount_difference !== null &&
                      item.amount_difference !== undefined &&
                      item.amount_difference.trim() !== ''
                        ? Number(item.amount_difference)
                        : null;
                    const diffClass =
                      diffNum === null || Number.isNaN(diffNum)
                        ? 'text-slate-500'
                        : diffNum < 0
                          ? 'text-red-700'
                          : diffNum > 0
                            ? 'text-emerald-700'
                            : 'text-slate-700';

                    return (
                      <tr key={item.utr_number} className="hover:bg-slate-50">
                        <td className="whitespace-nowrap px-6 py-3 font-mono font-medium text-navy-900">
                          {item.utr_number}
                        </td>
                        <td className="whitespace-nowrap px-6 py-3 text-slate-700">
                          {item.transaction_date && item.transaction_date.trim()
                            ? item.transaction_date
                            : 'N/A'}
                        </td>
                        <td
                          className={`whitespace-nowrap px-6 py-3 text-right font-medium tabular-nums ${diffClass}`}
                        >
                          {formatDifference(item.amount_difference)}
                        </td>
                        <td className="whitespace-nowrap px-6 py-3 text-right">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setDeleteTarget(item.utr_number)}
                            aria-label={`Delete ${item.utr_number}`}
                            className="text-red-600 hover:bg-red-50 hover:text-red-700"
                          >
                            <Trash2 className="h-4 w-4" />
                            Delete
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardBody>
      </Card>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete mismatched UTR?"
        description={
          deleteTarget
            ? `Are you sure you want to permanently remove "${deleteTarget}" from Neon PostgreSQL?`
            : ''
        }
        confirmLabel="Delete UTR"
        destructive
        loading={deleting}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void handleConfirmDelete()}
      />
    </div>
  );
}
