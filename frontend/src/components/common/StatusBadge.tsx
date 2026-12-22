import { Badge } from '@/components/ui/Badge';
import type { MatchCategory, ReconciliationStatus } from '@/types/api';

const MATCH_STATUS_CONFIG: Record<
  MatchCategory,
  { label: string; variant: 'success' | 'danger' | 'warning' }
> = {
  MATCHED: { label: 'Matched', variant: 'success' },
  AMOUNT_MISMATCH: { label: 'Amount Mismatch', variant: 'danger' },
  MISSING_IN_EXCEL: { label: 'Missing in Excel', variant: 'warning' },
  MISSING_IN_PDF: { label: 'Missing in PDF', variant: 'warning' },
  MISSING_RRN: { label: 'Missing RRN', variant: 'warning' },
};

export function MatchStatusBadge({ status }: { status: MatchCategory }) {
  const cfg = MATCH_STATUS_CONFIG[status] ?? {
    label: status,
    variant: 'warning' as const,
  };
  return <Badge variant={cfg.variant}>{cfg.label}</Badge>;
}

const SESSION_STATUS_CONFIG: Record<
  ReconciliationStatus,
  { label: string; variant: 'success' | 'danger' | 'warning' | 'info' | 'neutral' }
> = {
  completed: { label: 'Completed', variant: 'success' },
  processing: { label: 'Processing', variant: 'info' },
  queued: { label: 'Queued', variant: 'info' },
  files_uploaded: { label: 'Files Ready', variant: 'warning' },
  created: { label: 'Draft', variant: 'neutral' },
  failed: { label: 'Failed', variant: 'danger' },
};

export function SessionStatusBadge({ status }: { status: ReconciliationStatus }) {
  const cfg = SESSION_STATUS_CONFIG[status] ?? {
    label: status,
    variant: 'neutral' as const,
  };
  return <Badge variant={cfg.variant}>{cfg.label}</Badge>;
}
