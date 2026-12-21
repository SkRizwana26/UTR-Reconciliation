import { FileSpreadsheet, FileText, FileCode2 } from 'lucide-react';
import { Card, CardBody } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';

const FORMAT_SPECS = [
  {
    title: 'Excel Workbook (.xlsx)',
    icon: FileSpreadsheet,
    description:
      'Multi-sheet audit workbook containing Executive Summary, Matched UTRs, Amount Variances, Only in Excel, Only in Bank PDF, and Duplicates.',
    phase: 'Phase 4',
  },
  {
    title: 'CSV Flat Extract (.csv)',
    icon: FileCode2,
    description:
      'Machine-readable UTF-8 transaction export suitable for ERP re-import, BI dashboards, and automated exception tracking.',
    phase: 'Phase 4',
  },
  {
    title: 'Audit Summary PDF (.pdf)',
    icon: FileText,
    description:
      'Formatted sign-off package with reconciliation parameters, match ratios, variance totals, and operator audit metadata.',
    phase: 'Phase 4',
  },
];

export function ReportFormatCards() {
  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
      {FORMAT_SPECS.map((spec) => {
        const Icon = spec.icon;
        return (
          <Card key={spec.title}>
            <CardBody>
              <div className="flex items-start justify-between gap-2">
                <div className="flex h-9 w-9 items-center justify-center rounded-md border border-slate-200 bg-slate-50 text-navy-800">
                  <Icon className="h-5 w-5" aria-hidden="true" />
                </div>
                <Badge variant="warning">{spec.phase}</Badge>
              </div>
              <h3 className="mt-3 text-sm font-semibold text-navy-900">
                {spec.title}
              </h3>
              <p className="mt-1 text-xs leading-relaxed text-slate-600">
                {spec.description}
              </p>
            </CardBody>
          </Card>
        );
      })}
    </div>
  );
}
