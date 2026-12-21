import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Cell,
} from 'recharts';
import { BarChart3 } from 'lucide-react';
import { EmptyState } from '@/components/common/EmptyState';

export interface BreakdownDatum {
  category: string;
  count: number;
  color: string;
}

interface ReconciliationBreakdownChartProps {
  data: BreakdownDatum[];
}

/**
 * Displays reconciliation outcome distribution using Recharts.
 * Renders an honest empty state when no reconciliation jobs have produced data yet.
 */
export function ReconciliationBreakdownChart({
  data,
}: ReconciliationBreakdownChartProps) {
  const totalCount = data.reduce((sum, item) => sum + item.count, 0);

  if (totalCount === 0) {
    return (
      <EmptyState
        icon={BarChart3}
        title="No reconciliation data yet"
        description="Charts will populate automatically once real Excel and Bank PDF files are reconciled in Phase 3. No synthetic financial figures are displayed."
        className="py-14"
      />
    );
  }

  return (
    <div className="h-64 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 10, right: 12, left: 0, bottom: 8 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
          <XAxis
            dataKey="category"
            tick={{ fontSize: 12, fill: '#475569' }}
            axisLine={{ stroke: '#CBD5E1' }}
            tickLine={false}
          />
          <YAxis
            allowDecimals={false}
            tick={{ fontSize: 12, fill: '#475569' }}
            axisLine={false}
            tickLine={false}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: '#FFFFFF',
              borderColor: '#CBD5E1',
              borderRadius: '0.5rem',
              fontSize: '0.75rem',
            }}
          />
          <Bar dataKey="count" radius={[4, 4, 0, 0]} maxBarSize={56}>
            {data.map((entry) => (
              <Cell key={entry.category} fill={entry.color} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
