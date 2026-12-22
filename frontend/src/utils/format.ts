import type { CurrencyCode } from '@/types/api';

/** Formatting and utility helpers. */

export function formatBytes(bytes: number): string {
  if (bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / Math.pow(1024, index);
  return `${value.toFixed(index === 0 ? 0 : 2)} ${units[index]}`;
}

export function cn(...classes: Array<string | false | null | undefined>): string {
  return classes.filter(Boolean).join(' ');
}

const CURRENCY_LOCALE: Record<CurrencyCode, string> = {
  INR: 'en-IN',
  USD: 'en-US',
  EUR: 'de-DE',
  GBP: 'en-GB',
};

/** Format a fixed-point Decimal string cleanly without floating-point rounding bugs. */
export function formatCurrency(
  amount: string | number | null | undefined,
  currency: CurrencyCode = 'INR'
): string {
  if (amount === null || amount === undefined || amount === '') return '—';
  const raw = String(amount).trim();
  const num = Number(raw);
  if (Number.isNaN(num)) return raw;
  try {
    return new Intl.NumberFormat(CURRENCY_LOCALE[currency] ?? 'en-IN', {
      style: 'currency',
      currency,
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(num);
  } catch {
    return `${currency} ${raw}`;
  }
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export const MAX_UPLOAD_SIZE_MB =
  Number(import.meta.env.VITE_MAX_UPLOAD_SIZE_MB) || (import.meta.env.PROD ? 4 : 25);
export const EXCEL_EXTENSIONS = ['.xlsx', '.xls', '.csv'] as const;
export const PDF_EXTENSIONS = ['.pdf'] as const;
export const ALL_SUPPORTED_EXTENSIONS = [
  '.xlsx',
  '.xls',
  '.csv',
  '.pdf',
  '.png',
  '.jpg',
  '.jpeg',
  '.tif',
  '.tiff',
  '.txt',
] as const;
export const ALL_SUPPORTED_ACCEPT =
  '.xlsx,.xls,.csv,.pdf,.png,.jpg,.jpeg,.tif,.tiff,.txt,application/pdf,text/csv,text/plain,image/png,image/jpeg,image/tiff';

export function hasAllowedExtension(filename: string, allowed: readonly string[]): boolean {
  const lower = filename.toLowerCase();
  return allowed.some((ext) => lower.endsWith(ext));
}

export const WORKFLOW_STEPS = [
  {
    id: 1,
    shortTitle: 'Upload',
    title: 'File Upload',
    description: 'Upload Excel/CSV ledger and Bank Statement PDF.',
  },
  {
    id: 2,
    shortTitle: 'Preview',
    title: 'File Preview',
    description: 'Verify extracted rows, worksheets, PDF pages, and OCR diagnostics.',
  },
  {
    id: 3,
    shortTitle: 'Mapping',
    title: 'Column Mapping',
    description: 'Confirm or manually adjust UTR and Amount column mappings.',
  },
  {
    id: 4,
    shortTitle: 'Configure',
    title: 'Configuration',
    description: 'Review job name, duplicate handling, partial payments, and tolerance.',
  },
  {
    id: 5,
    shortTitle: 'Run',
    title: 'Execute',
    description: 'Run exact Decimal reconciliation against the FastAPI engine.',
  },
  {
    id: 6,
    shortTitle: 'Results',
    title: 'Results & Audit',
    description: 'Inspect matches, mismatches, missing entries, duplicates, and export reports.',
  },
] as const;
