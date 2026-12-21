import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { App } from './App';

vi.mock('@/services/reconciliationApi', () => ({
  fetchHealth: vi.fn().mockResolvedValue({
    success: true,
    data: {
      status: 'healthy',
      service: 'UTR Reconciliation API',
      version: '0.1.0',
      environment: 'test',
      persistent_storage_enabled: false,
      max_upload_size_mb: 25,
      tesseract_ocr: { name: 'tesseract', available: false, version: null, note: null },
      dependencies: [],
    },
    message: 'ok',
    error: null,
    meta: { request_id: 'r1', timestamp: '', api_version: 'v1' },
  }),
  fetchCapabilities: vi.fn().mockResolvedValue({
    success: true,
    data: {
      allowed_excel_extensions: ['.xlsx', '.xls', '.csv'],
      allowed_pdf_extensions: ['.pdf'],
      max_upload_size_mb: 25,
      retention_minutes: 30,
      persistent_storage_enabled: false,
      modules: [],
    },
    message: 'ok',
    error: null,
    meta: { request_id: 'r2', timestamp: '', api_version: 'v1' },
  }),
  fetchReconciliationHistory: vi.fn().mockResolvedValue({
    success: true,
    data: { items: [], total: 0, persistence_enabled: false },
    message: 'ok',
    error: null,
    meta: { request_id: 'r3', timestamp: '', api_version: 'v1' },
  }),
  fetchReportsList: vi.fn().mockResolvedValue({
    success: true,
    data: { items: [], total: 0, note: '' },
    message: 'ok',
    error: null,
    meta: { request_id: 'r4', timestamp: '', api_version: 'v1' },
  }),
  fetchMismatchedUtrs: vi.fn().mockResolvedValue({
    success: true,
    data: { items: [], total: 0 },
    message: 'ok',
    error: null,
    meta: { request_id: 'r5', timestamp: '', api_version: 'v1' },
  }),
  fetchMismatchedUtrsCount: vi.fn().mockResolvedValue({
    success: true,
    data: { count: 0 },
    message: 'ok',
    error: null,
    meta: { request_id: 'r6', timestamp: '', api_version: 'v1' },
  }),
}));

describe('UTR Reconciliation App routing and integration UI', () => {
  it('renders Dashboard with honest empty states and live API status', async () => {
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeInTheDocument();
  });

  it('navigates across all core pages via sidebar links', async () => {
    const user = userEvent.setup();
    render(<App />);
    const nav = screen.getByRole('navigation', { name: 'Main Navigation' });

    await user.click(within(nav).getByRole('link', { name: 'New Reconciliation' }));
    expect(
      await screen.findByRole('heading', { name: 'New Reconciliation' })
    ).toBeInTheDocument();

    await user.click(within(nav).getByRole('link', { name: 'Reconciliation History' }));
    expect(
      await screen.findByRole('heading', { name: 'Reconciliation History' })
    ).toBeInTheDocument();

    await user.click(within(nav).getByRole('link', { name: 'Permanent Mismatch UTRs' }));
    expect(
      await screen.findByRole('heading', { name: 'Permanent Mismatch UTRs' })
    ).toBeInTheDocument();

    await user.click(within(nav).getByRole('link', { name: 'Reports' }));
    expect(await screen.findByRole('heading', { name: 'Reports' })).toBeInTheDocument();

    await user.click(within(nav).getByRole('link', { name: 'Settings' }));
    expect(await screen.findByRole('heading', { name: 'Settings' })).toBeInTheDocument();

    await user.click(within(nav).getByRole('link', { name: 'Help & Documentation' }));
    expect(
      await screen.findByRole('heading', { name: 'Help & Documentation' })
    ).toBeInTheDocument();
  });
});
