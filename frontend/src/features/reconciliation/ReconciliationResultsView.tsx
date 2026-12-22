import { Fragment, useCallback, useEffect, useMemo, useState } from 'react';
import {
  Search,
  ChevronDown,
  ChevronRight,
  ChevronLeft,
  Download,
  Columns3,
  AlertTriangle,
  Copy,
  Layers,
  CheckCircle2,
  XCircle,
  FileSearch,
  ArrowUpDown,
} from 'lucide-react';
import { Card, CardBody, CardHeader } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { EmptyState } from '@/components/common/EmptyState';
import { Skeleton } from '@/components/common/Skeleton';
import { MatchStatusBadge } from '@/components/common/StatusBadge';
import { MetricCard } from '@/features/dashboard/MetricCard';
import { usePreferences } from '@/context/PreferencesContext';
import { useToast } from '@/context/ToastContext';
import {
  downloadReportFile,
  fetchReconciliationDuplicates,
  fetchReconciliationTransactions,
  generateReport,
} from '@/services/reconciliationApi';
import { extractApiErrorMessage } from '@/services/apiClient';
import type {
  DuplicateGroupItem,
  ReconciledTransactionItem,
  ReconciliationSummary,
  ReportFormat,
  ReportScope,
} from '@/types/api';
import { cn, formatCurrency } from '@/utils/format';

type ResultTab =
  | 'ALL'
  | 'MATCHED'
  | 'AMOUNT_MISMATCH'
  | 'MISSING_IN_EXCEL'
  | 'MISSING_IN_PDF'
  | 'MISSING_RRN'
  | 'DUPLICATES'
  | 'PARTIAL_PAYMENTS';

type SortField = 'utr_number' | 'excel_amount' | 'pdf_amount' | 'difference';

interface ReconciliationResultsViewProps {
  sessionId: string;
  summary: ReconciliationSummary;
  jobName?: string | null;
}

const DEFAULT_VISIBLE_COLS = {
  excelAmount: true,
  pdfAmount: true,
  difference: true,
  absDifference: true,
  status: true,
  excelCount: true,
  pdfCount: true,
};

export function ReconciliationResultsView({
  sessionId,
  summary,
  jobName,
}: ReconciliationResultsViewProps) {
  const { preferences } = usePreferences();
  const { notify } = useToast();

  const [activeTab, setActiveTab] = useState<ResultTab>('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [minAmountFilter, setMinAmountFilter] = useState('');
  const [sortField, setSortField] = useState<SortField>('utr_number');
  const [sortAsc, setSortAsc] = useState(true);
  const [page, setPage] = useState(0);
  const pageSize = 25;

  const [items, setItems] = useState<ReconciledTransactionItem[]>([]);
  const [duplicates, setDuplicates] = useState<DuplicateGroupItem[]>([]);
  const [totalItems, setTotalItems] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expandedUtrs, setExpandedUtrs] = useState<Set<string>>(new Set());
  const [visibleCols, setVisibleCols] = useState(DEFAULT_VISIBLE_COLS);
  const [showColMenu, setShowColMenu] = useState(false);
  const [exporting, setExporting] = useState(false);

  const loadData = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setError(null);
      try {
        if (activeTab === 'DUPLICATES') {
          const res = await fetchReconciliationDuplicates({
            sessionId,
            limit: pageSize,
            offset: page * pageSize,
            signal,
          });
          setDuplicates(res.data?.items ?? []);
          setTotalItems(res.data?.total ?? 0);
          return;
        }

        const statusFilter =
          activeTab === 'ALL' || activeTab === 'PARTIAL_PAYMENTS'
            ? undefined
            : activeTab;

        const res = await fetchReconciliationTransactions({
          sessionId,
          status: statusFilter,
          q: searchQuery || undefined,
          limit: activeTab === 'PARTIAL_PAYMENTS' ? 200 : pageSize,
          offset: activeTab === 'PARTIAL_PAYMENTS' ? 0 : page * pageSize,
          signal,
        });

        let rows = res.data?.items ?? [];
        if (activeTab === 'PARTIAL_PAYMENTS') {
          rows = rows.filter((r) => r.is_partial_payment || r.is_aggregated);
          setTotalItems(rows.length);
        } else {
          setTotalItems(res.data?.total ?? 0);
        }
        setItems(rows);
      } catch (err) {
        if (signal?.aborted) return;
        setError(extractApiErrorMessage(err));
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [activeTab, page, searchQuery, sessionId]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadData(controller.signal);
    return () => controller.abort();
  }, [loadData]);

  const filteredAndSortedItems = useMemo(() => {
    let rows = [...items];
    const minAmt = minAmountFilter.trim() ? Number(minAmountFilter) : null;
    if (minAmt !== null && !Number.isNaN(minAmt)) {
      rows = rows.filter((r) => {
        const refAmt = Math.abs(Number(r.pdf_amount ?? r.excel_amount ?? 0));
        return refAmt >= minAmt;
      });
    }

    rows.sort((a, b) => {
      let cmp = 0;
      if (sortField === 'utr_number') {
        cmp = a.utr_number.localeCompare(b.utr_number);
      } else {
        const av = Number(a[sortField] ?? 0);
        const bv = Number(b[sortField] ?? 0);
        cmp = av - bv;
      }
      return sortAsc ? cmp : -cmp;
    });
    return rows;
  }, [items, minAmountFilter, sortAsc, sortField]);

  const toggleExpand = (utr: string) => {
    setExpandedUtrs((prev) => {
      const next = new Set(prev);
      if (next.has(utr)) next.delete(utr);
      else next.add(utr);
      return next;
    });
  };

  const toggleSort = (field: SortField) => {
    if (sortField === field) setSortAsc((p) => !p);
    else {
      setSortField(field);
      setSortAsc(true);
    }
  };

  const handleExport = async (format: ReportFormat) => {
    setExporting(true);
    const scopeMap: Record<ResultTab, ReportScope> = {
      ALL: 'all',
      MATCHED: 'all',
      AMOUNT_MISMATCH: 'discrepancies',
      MISSING_IN_EXCEL: 'missing',
      MISSING_IN_PDF: 'missing',
      MISSING_RRN: 'discrepancies',
      DUPLICATES: 'duplicates',
      PARTIAL_PAYMENTS: 'all',
    };
    try {
      const gen = await generateReport(sessionId, {
        format,
        scope: scopeMap[activeTab],
        include_matched: activeTab === 'ALL' || activeTab === 'MATCHED' || activeTab === 'PARTIAL_PAYMENTS',
        include_discrepancies: activeTab !== 'MATCHED',
        include_summary_sheet: true,
        report_title: jobName || undefined,
      });
      if (gen.data) {
        await downloadReportFile(gen.data);
        notify({
          type: 'success',
          title: 'Report exported',
          message: `Downloaded ${gen.data.filename}.`,
        });
      }
    } catch (err) {
      notify({
        type: 'error',
        title: 'Export failed',
        message: extractApiErrorMessage(err),
      });
    } finally {
      setExporting(false);
    }
  };

  const tabs: Array<{ id: ResultTab; label: string; count: number }> = [
    { id: 'ALL', label: 'All Transactions', count: summary.total_reconciled_groups },
    { id: 'MATCHED', label: 'Matched', count: summary.matched_count },
    { id: 'AMOUNT_MISMATCH', label: 'Amount Mismatch', count: summary.amount_mismatch_count },
    { id: 'MISSING_IN_EXCEL', label: 'Missing in Excel', count: summary.missing_in_excel_count },
    { id: 'MISSING_IN_PDF', label: 'Missing in PDF', count: summary.missing_in_pdf_count },
    { id: 'MISSING_RRN', label: 'Missing RRN', count: summary.missing_rrn_count ?? 0 },
    {
      id: 'DUPLICATES',
      label: 'Duplicates',
      count: summary.duplicate_utr_excel_count + summary.duplicate_utr_pdf_count,
    },
    { id: 'PARTIAL_PAYMENTS', label: 'Partial Payments', count: summary.partial_payment_match_count },
  ];

  const totalPages = Math.max(1, Math.ceil(totalItems / pageSize));

  return (
    <div className="space-y-6">
      {/* Summary KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <MetricCard
          label="Total Excel Records"
          value={String(summary.total_excel_records)}
          helper={`Total: ${formatCurrency(summary.total_excel_amount, preferences.currency)}`}
          icon={Layers}
        />
        <MetricCard
          label="Total PDF Records"
          value={String(summary.total_pdf_records)}
          helper={`Total: ${formatCurrency(summary.total_pdf_amount, preferences.currency)}`}
          icon={FileSearch}
        />
        <MetricCard
          label="Matched"
          value={String(summary.matched_count)}
          helper={`${summary.match_rate_percent.toFixed(1)}% match rate`}
          icon={CheckCircle2}
          tone="success"
        />
        <MetricCard
          label="Amount Mismatch"
          value={String(summary.amount_mismatch_count)}
          helper={`Abs Discrepancy: ${formatCurrency(summary.total_absolute_discrepancy, preferences.currency)}`}
          icon={XCircle}
          tone="danger"
        />
        <MetricCard
          label="Missing in Excel"
          value={String(summary.missing_in_excel_count)}
          helper="Present only in Bank PDF"
          icon={AlertTriangle}
          tone="warning"
        />
        <MetricCard
          label="Missing in PDF"
          value={String(summary.missing_in_pdf_count)}
          helper="Present only in Excel ledger"
          icon={AlertTriangle}
          tone="warning"
        />
        <MetricCard
          label="Duplicate UTRs"
          value={String(summary.duplicate_utr_excel_count + summary.duplicate_utr_pdf_count)}
          helper={`Excel: ${summary.duplicate_utr_excel_count} · PDF: ${summary.duplicate_utr_pdf_count}`}
          icon={Copy}
          tone={
            summary.duplicate_utr_excel_count + summary.duplicate_utr_pdf_count > 0
              ? 'warning'
              : 'default'
          }
        />
        <MetricCard
          label="Net Variance"
          value={formatCurrency(summary.net_variance, preferences.currency)}
          helper={`Matched UTRs: PDF − Excel (${summary.execution_time_ms.toFixed(1)} ms)`}
          icon={ArrowUpDown}
          tone={Number(summary.net_variance) === 0 ? 'success' : 'danger'}
        />
      </div>

      {/* Tabs + Controls + Table */}
      <Card>
        <CardHeader className="space-y-4">
          {/* Discrepancy Tabs */}
          <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Reconciliation categories">
            {tabs.map((tab) => {
              const active = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  role="tab"
                  type="button"
                  aria-selected={active}
                  onClick={() => {
                    setActiveTab(tab.id);
                    setPage(0);
                  }}
                  className={cn(
                    'inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs font-medium transition-colors',
                    active
                      ? 'border-blue-700 bg-blue-700 text-white'
                      : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100'
                  )}
                >
                  <span>{tab.label}</span>
                  <span
                    className={cn(
                      'rounded px-1.5 py-0.5 text-[10px] font-semibold tabular-nums',
                      active ? 'bg-blue-600 text-white' : 'bg-white text-slate-600'
                    )}
                  >
                    {tab.count}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Search, amount filter, column toggle, export */}
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div className="flex flex-1 flex-col gap-2 sm:flex-row sm:items-center">
              {activeTab !== 'DUPLICATES' && (
                <>
                  <div className="relative flex-1 sm:max-w-xs">
                    <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                    <input
                      type="text"
                      value={searchQuery}
                      onChange={(e) => {
                        setSearchQuery(e.target.value);
                        setPage(0);
                      }}
                      placeholder="Search by UTR or narration…"
                      aria-label="Search by UTR"
                      className="h-9 w-full rounded-md border border-slate-300 bg-white pl-9 pr-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600"
                    />
                  </div>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={minAmountFilter}
                    onChange={(e) => setMinAmountFilter(e.target.value)}
                    placeholder="Min amount…"
                    aria-label="Filter by minimum amount"
                    className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600 sm:w-36"
                  />
                </>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {activeTab !== 'DUPLICATES' && (
                <div className="relative">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setShowColMenu((v) => !v)}
                  >
                    <Columns3 className="h-3.5 w-3.5" />
                    Columns
                  </Button>
                  {showColMenu && (
                    <div className="absolute right-0 z-20 mt-1 w-48 rounded-lg border border-slate-200 bg-white p-2 shadow-lg">
                      {(
                        [
                          ['excelAmount', 'Excel Amount'],
                          ['pdfAmount', 'PDF Amount'],
                          ['difference', 'Difference'],
                          ['absDifference', 'Absolute Diff'],
                          ['status', 'Status'],
                          ['excelCount', 'Excel Count'],
                          ['pdfCount', 'PDF Count'],
                        ] as const
                      ).map(([key, label]) => (
                        <label
                          key={key}
                          className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 text-xs text-slate-700 hover:bg-slate-50"
                        >
                          <input
                            type="checkbox"
                            checked={visibleCols[key]}
                            onChange={(e) =>
                              setVisibleCols((prev) => ({
                                ...prev,
                                [key]: e.target.checked,
                              }))
                            }
                            className="h-3.5 w-3.5 rounded border-slate-300 text-blue-700"
                          />
                          {label}
                        </label>
                      ))}
                    </div>
                  )}
                </div>
              )}

              <Button
                variant="outline"
                size="sm"
                disabled={exporting}
                onClick={() => void handleExport('csv')}
              >
                <Download className="h-3.5 w-3.5" />
                Export CSV
              </Button>
              <Button
                variant="primary"
                size="sm"
                disabled={exporting}
                onClick={() => void handleExport('xlsx')}
              >
                <Download className="h-3.5 w-3.5" />
                Export XLSX
              </Button>
            </div>
          </div>
        </CardHeader>

        <CardBody className="p-0">
          {error && (
            <div className="m-4 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700">
              {error}
            </div>
          )}

          {loading ? (
            <div className="space-y-2 p-5">
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
            </div>
          ) : activeTab === 'DUPLICATES' ? (
            duplicates.length === 0 ? (
              <div className="p-6">
                <EmptyState
                  icon={Copy}
                  title="No duplicate UTRs detected"
                  description="All UTR numbers in this reconciliation appeared at most once per source file."
                />
              </div>
            ) : (
              <div className="divide-y divide-slate-200">
                {duplicates.map((dup) => (
                  <div key={dup.utr_number} className="p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-sm font-semibold text-navy-900">
                          {dup.utr_number}
                        </span>
                        {dup.duplicate_in_excel && (
                          <Badge variant="warning">Excel ×{dup.excel_count}</Badge>
                        )}
                        {dup.duplicate_in_pdf && (
                          <Badge variant="warning">PDF ×{dup.pdf_count}</Badge>
                        )}
                        {dup.aggregated_in_reconciliation && (
                          <Badge variant="info">Aggregated</Badge>
                        )}
                      </div>
                      <div className="tabular-nums text-xs text-slate-600">
                        Excel Total: <strong>{formatCurrency(dup.excel_total, preferences.currency)}</strong> · PDF Total:{' '}
                        <strong>{formatCurrency(dup.pdf_total, preferences.currency)}</strong>
                      </div>
                    </div>
                    <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                      <div className="rounded-md border border-slate-200 bg-slate-50 p-3 text-xs">
                        <p className="mb-1.5 font-semibold text-slate-700">
                          Excel Occurrences ({dup.excel_transactions.length})
                        </p>
                        {dup.excel_transactions.length === 0 ? (
                          <p className="text-slate-500">None</p>
                        ) : (
                          <ul className="space-y-1">
                            {dup.excel_transactions.map((t, i) => (
                              <li key={i} className="flex justify-between gap-2">
                                <span>
                                  {t.source_filename ? `${t.source_filename} · ` : ''}
                                  Row #{t.row_number} ({t.raw_utr})
                                </span>
                                <span className="tabular-nums font-medium">
                                  {formatCurrency(t.amount, preferences.currency)}
                                </span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                      <div className="rounded-md border border-slate-200 bg-slate-50 p-3 text-xs">
                        <p className="mb-1.5 font-semibold text-slate-700">
                          PDF Occurrences ({dup.pdf_transactions.length})
                        </p>
                        {dup.pdf_transactions.length === 0 ? (
                          <p className="text-slate-500">None</p>
                        ) : (
                          <ul className="space-y-1">
                            {dup.pdf_transactions.map((t, i) => (
                              <li key={i} className="flex justify-between gap-2">
                                <span>
                                  {t.source_filename ? `${t.source_filename} · ` : ''}
                                  {t.page_number ? `Pg ${t.page_number}, ` : ''}Row #{t.row_number} ({t.raw_utr})
                                </span>
                                <span className="tabular-nums font-medium">
                                  {formatCurrency(t.amount, preferences.currency)}
                                </span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )
          ) : filteredAndSortedItems.length === 0 ? (
            <div className="p-6">
              <EmptyState
                icon={FileSearch}
                title="No matching transactions"
                description="Try clearing your search or amount filter, or switch to another reconciliation tab."
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-600">
                  <tr>
                    <th className="w-8 px-3 py-3" aria-label="Expand" />
                    <th className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => toggleSort('utr_number')}
                        className="inline-flex items-center gap-1 hover:text-navy-900"
                      >
                        UTR Number
                        <ArrowUpDown className="h-3 w-3" />
                      </button>
                    </th>
                    {visibleCols.excelAmount && (
                      <th className="px-4 py-3 text-right">
                        <button
                          type="button"
                          onClick={() => toggleSort('excel_amount')}
                          className="inline-flex items-center gap-1 hover:text-navy-900"
                        >
                          Excel Amount
                          <ArrowUpDown className="h-3 w-3" />
                        </button>
                      </th>
                    )}
                    {visibleCols.pdfAmount && (
                      <th className="px-4 py-3 text-right">
                        <button
                          type="button"
                          onClick={() => toggleSort('pdf_amount')}
                          className="inline-flex items-center gap-1 hover:text-navy-900"
                        >
                          PDF Amount
                          <ArrowUpDown className="h-3 w-3" />
                        </button>
                      </th>
                    )}
                    {visibleCols.difference && (
                      <th className="px-4 py-3 text-right">
                        <button
                          type="button"
                          onClick={() => toggleSort('difference')}
                          className="inline-flex items-center gap-1 hover:text-navy-900"
                        >
                          Difference
                          <ArrowUpDown className="h-3 w-3" />
                        </button>
                      </th>
                    )}
                    {visibleCols.absDifference && (
                      <th className="px-4 py-3 text-right">Abs Diff</th>
                    )}
                    {visibleCols.status && <th className="px-4 py-3">Status</th>}
                    {visibleCols.excelCount && (
                      <th className="px-3 py-3 text-center">Excel #</th>
                    )}
                    {visibleCols.pdfCount && (
                      <th className="px-3 py-3 text-center">PDF #</th>
                    )}
                    <th className="px-4 py-3">Flags</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {filteredAndSortedItems.map((row) => {
                    const expanded = expandedUtrs.has(row.utr_number);
                    const diffNum = Number(row.difference ?? 0);
                    return (
                      <Fragment key={row.utr_number}>
                        <tr className="hover:bg-slate-50/80">
                          <td className="px-3 py-2.5">
                            <button
                              type="button"
                              onClick={() => toggleExpand(row.utr_number)}
                              className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                              aria-label={`${expanded ? 'Collapse' : 'Expand'} details for ${row.utr_number}`}
                            >
                              {expanded ? (
                                <ChevronDown className="h-4 w-4" />
                              ) : (
                                <ChevronRight className="h-4 w-4" />
                              )}
                            </button>
                          </td>
                          <td className="whitespace-nowrap px-4 py-2.5 font-mono font-medium text-navy-900">
                            {row.utr_number}
                          </td>
                          {visibleCols.excelAmount && (
                            <td className="tabular-nums whitespace-nowrap px-4 py-2.5 text-right text-slate-700">
                              {formatCurrency(row.excel_amount, preferences.currency)}
                            </td>
                          )}
                          {visibleCols.pdfAmount && (
                            <td className="tabular-nums whitespace-nowrap px-4 py-2.5 text-right text-slate-700">
                              {formatCurrency(row.pdf_amount, preferences.currency)}
                            </td>
                          )}
                          {visibleCols.difference && (
                            <td
                              className={cn(
                                'tabular-nums whitespace-nowrap px-4 py-2.5 text-right font-medium',
                                row.status === 'AMOUNT_MISMATCH'
                                  ? 'text-red-700'
                                  : row.status === 'MATCHED' || diffNum === 0
                                    ? 'text-emerald-700'
                                    : 'text-amber-700'
                              )}
                            >
                              {formatCurrency(row.difference, preferences.currency)}
                            </td>
                          )}
                          {visibleCols.absDifference && (
                            <td className="tabular-nums whitespace-nowrap px-4 py-2.5 text-right text-slate-600">
                              {formatCurrency(row.absolute_difference, preferences.currency)}
                            </td>
                          )}
                          {visibleCols.status && (
                            <td className="whitespace-nowrap px-4 py-2.5">
                              <MatchStatusBadge status={row.status} />
                            </td>
                          )}
                          {visibleCols.excelCount && (
                            <td className="tabular-nums px-3 py-2.5 text-center text-slate-600">
                              {row.excel_count}
                            </td>
                          )}
                          {visibleCols.pdfCount && (
                            <td className="tabular-nums px-3 py-2.5 text-center text-slate-600">
                              {row.pdf_count}
                            </td>
                          )}
                          <td className="whitespace-nowrap px-4 py-2.5">
                            <div className="flex items-center gap-1">
                              {(row.is_duplicate_in_excel || row.is_duplicate_in_pdf) && (
                                <Badge variant="warning">Dup</Badge>
                              )}
                              {row.is_partial_payment && (
                                <Badge variant="info">Partial</Badge>
                              )}
                              {row.needs_manual_review && (
                                <Badge variant="warning">Review</Badge>
                              )}
                            </div>
                          </td>
                        </tr>
                        {expanded && (
                          <tr className="bg-slate-50/90">
                            <td colSpan={10} className="px-6 py-4">
                              {row.notes.length > 0 && (
                                <div className="mb-3 rounded-md border border-slate-200 bg-white px-3 py-2 text-xs text-slate-700">
                                  <strong>Audit Notes:</strong> {row.notes.join(' ')}
                                </div>
                              )}
                              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                                <div className="rounded-md border border-slate-200 bg-white p-3">
                                  <p className="mb-2 text-xs font-semibold text-navy-900">
                                    Original Excel Rows ({row.excel_transactions.length})
                                  </p>
                                  {row.excel_transactions.length === 0 ? (
                                    <p className="text-xs text-slate-500">
                                      No matching rows in Excel ledger.
                                    </p>
                                  ) : (
                                    <ul className="space-y-1.5 text-xs">
                                      {row.excel_transactions.map((t, i) => (
                                        <li
                                          key={i}
                                          className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-1 last:border-none"
                                        >
                                          <span className="text-slate-700">
                                            {t.source_filename ? `${t.source_filename} · ` : ''}
                                            Row #{t.row_number} · <code className="text-[11px]">{t.raw_utr}</code>
                                            {t.date ? ` · ${t.date}` : ''}
                                          </span>
                                          <span className="tabular-nums font-semibold text-navy-900">
                                            {formatCurrency(t.amount, preferences.currency)}
                                          </span>
                                        </li>
                                      ))}
                                    </ul>
                                  )}
                                </div>
                                <div className="rounded-md border border-slate-200 bg-white p-3">
                                  <p className="mb-2 text-xs font-semibold text-navy-900">
                                    Original Bank PDF Rows ({row.pdf_transactions.length})
                                  </p>
                                  {row.pdf_transactions.length === 0 ? (
                                    <p className="text-xs text-slate-500">
                                      No matching rows in Bank PDF statement.
                                    </p>
                                  ) : (
                                    <ul className="space-y-1.5 text-xs">
                                      {row.pdf_transactions.map((t, i) => (
                                        <li
                                          key={i}
                                          className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-1 last:border-none"
                                        >
                                          <span className="text-slate-700">
                                            {t.source_filename ? `${t.source_filename} · ` : ''}
                                            {t.page_number ? `Pg ${t.page_number}, ` : ''}Row #{t.row_number} ·{' '}
                                            <code className="text-[11px]">{t.raw_utr}</code>
                                            {t.date ? ` · ${t.date}` : ''}
                                          </span>
                                          <span className="tabular-nums font-semibold text-navy-900">
                                            {formatCurrency(t.amount, preferences.currency)}
                                          </span>
                                        </li>
                                      ))}
                                    </ul>
                                  )}
                                </div>
                              </div>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* Pagination */}
          {activeTab !== 'PARTIAL_PAYMENTS' && totalItems > 0 && (
            <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-600">
              <span>
                Page {page + 1} of {totalPages} ({totalItems} total)
              </span>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page === 0}
                  onClick={() => setPage((p) => Math.max(0, p - 1))}
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Prev
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page + 1 >= totalPages}
                  onClick={() => setPage((p) => p + 1)}
                >
                  Next
                  <ChevronRight className="h-3.5 w-3.5" />
                </Button>
              </div>
            </div>
          )}
        </CardBody>
      </Card>
    </div>
  );
}
