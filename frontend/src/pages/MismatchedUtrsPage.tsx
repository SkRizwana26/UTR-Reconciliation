import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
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
  bulkDeleteMismatchedUtrs,
  deleteMismatchedUtr,
  fetchMismatchedUtrs,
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
  const [selectedUtrs, setSelectedUtrs] = useState<Set<string>>(new Set());
  const [bulkConfirmOpen, setBulkConfirmOpen] = useState(false);
  const [bulkDeleting, setBulkDeleting] = useState(false);
  const activeControllerRef = useRef<AbortController | null>(null);
  const selectAllRef = useRef<HTMLInputElement | null>(null);

  const loadData = useCallback(
    async (query: string) => {
      activeControllerRef.current?.abort();
      const controller = new AbortController();
      activeControllerRef.current = controller;
      setLoading(true);
      setError(null);
      try {
        const listRes = await fetchMismatchedUtrs(query, controller.signal);
        if (controller.signal.aborted) return;
        const nextItems = listRes.data?.items ?? [];
        setItems(nextItems);
        setTotalCount(listRes.data?.total_stored ?? listRes.data?.total ?? 0);
        const visibleSet = new Set(nextItems.map((i) => i.utr_number));
        setSelectedUtrs((prev) => {
          const filtered = new Set([...prev].filter((u) => visibleSet.has(u)));
          return filtered.size === prev.size ? prev : filtered;
        });
      } catch (err) {
        if (controller.signal.aborted) return;
        setItems([]);
        setTotalCount(null);
        setSelectedUtrs(new Set());
        setError(extractApiErrorMessage(err));
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    },
    []
  );

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadData(search);
    }, 200);
    return () => {
      window.clearTimeout(timer);
      activeControllerRef.current?.abort();
    };
  }, [loadData, search]);

  const displayedUtrs = useMemo(() => items.map((i) => i.utr_number), [items]);
  const allSelected = displayedUtrs.length > 0 && displayedUtrs.every((u) => selectedUtrs.has(u));
  const someSelected = displayedUtrs.some((u) => selectedUtrs.has(u)) && !allSelected;

  useEffect(() => {
    if (selectAllRef.current) {
      selectAllRef.current.indeterminate = someSelected;
    }
  }, [someSelected]);

  const toggleSelectAll = () => {
    if (allSelected) {
      setSelectedUtrs(new Set());
    } else {
      setSelectedUtrs(new Set(displayedUtrs));
    }
  };

  const toggleRow = (utr: string) => {
    setSelectedUtrs((prev) => {
      const next = new Set(prev);
      if (next.has(utr)) next.delete(utr);
      else next.add(utr);
      return next;
    });
  };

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

  const handleConfirmBulkDelete = async () => {
    const targets = Array.from(selectedUtrs);
    if (targets.length === 0) return;
    setBulkDeleting(true);
    try {
      const res = await bulkDeleteMismatchedUtrs(targets);
      const count = res.data?.deleted_count ?? targets.length;
      notify({
        type: 'success',
        title: 'UTRs deleted',
        message: `Removed ${count} mismatched UTR record(s) from Neon PostgreSQL.`,
      });
      setBulkConfirmOpen(false);
      setSelectedUtrs(new Set());
      await loadData(search);
    } catch (err) {
      notify({
        type: 'error',
        title: 'Bulk delete failed',
        message: extractApiErrorMessage(err),
      });
    } finally {
      setBulkDeleting(false);
    }
  };

  const isConfigError = Boolean(
    error && (error.includes('not configured') || error.includes('DATABASE_URL'))
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Permanent Mismatch UTRs"
        description="UTR numbers with AMOUNT MISMATCH status stored permanently in Neon PostgreSQL. Missing-status and matched UTRs are excluded."
        actions={
          <div className="flex items-center gap-2">
            {selectedUtrs.size > 0 && (
              <Button
                variant="danger"
                size="sm"
                onClick={() => setBulkConfirmOpen(true)}
                disabled={loading || bulkDeleting}
              >
                <Trash2 className="h-4 w-4" />
                Delete Selected ({selectedUtrs.size})
              </Button>
            )}
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                if (!loading) void loadData(search);
              }}
              disabled={loading}
            >
              <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
          </div>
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
              {isConfigError ? (
                <>
                  Configure <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs">DATABASE_URL</code> in{' '}
                  <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs">backend/.env</code> and click Refresh.
                </>
              ) : (
                <>Could not load mismatched UTRs from Neon PostgreSQL. Please click Refresh to retry.</>
              )}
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
                    <th scope="col" className="w-12 px-4 py-3">
                      <input
                        ref={selectAllRef}
                        type="checkbox"
                        checked={allSelected}
                        onChange={toggleSelectAll}
                        aria-label="Select all mismatched UTRs"
                        className="h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                      />
                    </th>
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
                        <td className="px-4 py-3">
                          <input
                            type="checkbox"
                            checked={selectedUtrs.has(item.utr_number)}
                            onChange={() => toggleRow(item.utr_number)}
                            aria-label={`Select ${item.utr_number}`}
                            className="h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                          />
                        </td>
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

      <ConfirmDialog
        open={bulkConfirmOpen}
        title={`Delete ${selectedUtrs.size} selected UTR${selectedUtrs.size === 1 ? '' : 's'}?`}
        description={`Are you sure you want to permanently remove ${selectedUtrs.size} selected mismatched UTR record${selectedUtrs.size === 1 ? '' : 's'} from Neon PostgreSQL?`}
        confirmLabel={`Delete Selected (${selectedUtrs.size})`}
        destructive
        loading={bulkDeleting}
        onCancel={() => setBulkConfirmOpen(false)}
        onConfirm={() => void handleConfirmBulkDelete()}
      />
    </div>
  );
}
