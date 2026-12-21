import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi } from 'vitest';
import { ReconciliationResultsView } from './ReconciliationResultsView';
import { PreferencesProvider } from '@/context/PreferencesContext';
import { ToastProvider } from '@/context/ToastContext';

const mockTransactions = vi.hoisted(() => [
  {
    utr_number: 'HDFC20260001',
    status: 'MATCHED' as const,
    excel_amount: '1000.10',
    pdf_amount: '1000.10',
    difference: '0.00',
    absolute_difference: '0.00',
    excel_count: 1,
    pdf_count: 1,
    is_duplicate_in_excel: false,
    is_duplicate_in_pdf: false,
    is_aggregated: false,
    is_partial_payment: false,
    needs_manual_review: false,
    notes: [],
    excel_transactions: [
      {
        source: 'excel',
        row_number: 2,
        page_number: null,
        raw_utr: 'HDFC-2026-0001',
        normalized_utr: 'HDFC20260001',
        raw_amount: '1000.10',
        amount: '1000.10',
        date: '2026-12-01',
        description: 'Vendor A',
        valid: true,
        warnings: [],
        errors: [],
        original_data: {},
      },
    ],
    pdf_transactions: [],
  },
  {
    utr_number: 'PARTIAL999',
    status: 'AMOUNT_MISMATCH' as const,
    excel_amount: '2000.00',
    pdf_amount: '2050.00',
    difference: '50.00',
    absolute_difference: '50.00',
    excel_count: 2,
    pdf_count: 1,
    is_duplicate_in_excel: true,
    is_duplicate_in_pdf: false,
    is_aggregated: true,
    is_partial_payment: true,
    needs_manual_review: true,
    notes: ['Aggregated by UTR (Excel: 2 row(s), PDF: 1 row(s)).'],
    excel_transactions: [],
    pdf_transactions: [],
  },
]);

vi.mock('@/services/reconciliationApi', () => ({
  fetchReconciliationTransactions: vi.fn().mockResolvedValue({
    success: true,
    message: 'OK',
    data: {
      session_id: 's1',
      items: mockTransactions,
      total: 2,
      limit: 25,
      offset: 0,
      status_filter: null,
      search_query: null,
      needs_manual_review: null,
    },
    error: null,
    meta: { request_id: 'r1', timestamp: '2026-12-20T00:00:00Z', api_version: 'v1' },
  }),
  fetchReconciliationDuplicates: vi.fn().mockResolvedValue({
    success: true,
    message: 'OK',
    data: { session_id: 's1', items: [], total: 0, limit: 25, offset: 0 },
    error: null,
    meta: { request_id: 'r1', timestamp: '2026-12-20T00:00:00Z', api_version: 'v1' },
  }),
  generateReport: vi.fn().mockResolvedValue({
    success: true,
    message: 'OK',
    data: {
      report_id: 'rep1',
      job_id: 's1',
      format: 'csv',
      scope: 'all',
      filename: 'test.csv',
      content_type: 'text/csv',
      generated_at: '2026-12-20T00:00:00Z',
      size_bytes: 120,
      implementation_phase: 'Phase 3',
    },
    error: null,
    meta: { request_id: 'r1', timestamp: '2026-12-20T00:00:00Z', api_version: 'v1' },
  }),
  downloadReportFile: vi.fn().mockResolvedValue(undefined),
}));

const summary = {
  session_id: 's1',
  total_excel_records: 3,
  total_pdf_records: 2,
  invalid_excel_records: 0,
  invalid_pdf_records: 0,
  unique_excel_utr_count: 2,
  unique_pdf_utr_count: 2,
  total_reconciled_groups: 2,
  matched_count: 1,
  amount_mismatch_count: 1,
  missing_in_excel_count: 0,
  missing_in_pdf_count: 0,
  duplicate_utr_excel_count: 1,
  duplicate_utr_pdf_count: 0,
  duplicate_extra_excel_rows: 1,
  duplicate_extra_pdf_rows: 0,
  partial_payment_match_count: 1,
  manual_review_count: 1,
  total_excel_amount: '3000.10',
  total_pdf_amount: '3050.10',
  total_matched_excel_amount: '1000.10',
  total_matched_pdf_amount: '1000.10',
  total_absolute_discrepancy: '50.00',
  net_variance: '50.00',
  match_rate_percent: 50.0,
  execution_time_ms: 1.25,
};

describe('ReconciliationResultsView', () => {
  it('renders summary metrics, transactions, expandable audit row, and export buttons', async () => {
    const user = userEvent.setup();
    render(
      <PreferencesProvider>
        <ToastProvider>
          <ReconciliationResultsView sessionId="s1" summary={summary} jobName="Audit" />
        </ToastProvider>
      </PreferencesProvider>
    );

    expect(await screen.findByText('HDFC20260001')).toBeInTheDocument();
    expect(screen.getByText('PARTIAL999')).toBeInTheDocument();
    expect(screen.getByText('Net Variance')).toBeInTheDocument();

    // Expand row to view original transaction audit details
    await user.click(screen.getByRole('button', { name: 'Expand details for HDFC20260001' }));
    expect(screen.getByText(/HDFC-2026-0001/)).toBeInTheDocument();

    // Export CSV triggers backend generateReport + downloadReportFile
    const { generateReport, downloadReportFile } = await import('@/services/reconciliationApi');
    await user.click(screen.getByRole('button', { name: 'Export CSV' }));
    expect(generateReport).toHaveBeenCalled();
    expect(downloadReportFile).toHaveBeenCalled();
  });
});
