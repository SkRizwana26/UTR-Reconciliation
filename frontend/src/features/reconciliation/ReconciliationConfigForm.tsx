import type { MatchingMode, ReconciliationConfigState } from '@/types/api';

interface ReconciliationConfigFormProps {
  value: ReconciliationConfigState;
  onChange: (next: ReconciliationConfigState) => void;
}

export function ReconciliationConfigForm({
  value,
  onChange,
}: ReconciliationConfigFormProps) {
  const update = <K extends keyof ReconciliationConfigState>(
    key: K,
    val: ReconciliationConfigState[K]
  ) => {
    onChange({ ...value, [key]: val });
  };

  return (
    <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
      <div className="space-y-4">
        <div>
          <label
            htmlFor="matching-mode"
            className="mb-1 block text-xs font-semibold uppercase tracking-wider text-slate-600"
          >
            Matching Strategy
          </label>
          <select
            id="matching-mode"
            value={value.matchingMode}
            onChange={(e) => update('matchingMode', e.target.value as MatchingMode)}
            className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600"
          >
            <option value="normalized_utr">Normalized UTR (Recommended)</option>
            <option value="exact">Exact Character Match</option>
            <option value="fuzzy_assisted">Fuzzy-Assisted Review (OCR tolerance)</option>
          </select>
          <p className="mt-1 text-xs text-slate-500">
            Controls how UTR strings are standardized before comparison in Phase 3.
          </p>
        </div>

        <div>
          <label
            htmlFor="amount-tolerance"
            className="mb-1 block text-xs font-semibold uppercase tracking-wider text-slate-600"
          >
            Amount Tolerance
          </label>
          <input
            id="amount-tolerance"
            type="number"
            min="0"
            max="10000"
            step="0.01"
            value={value.amountTolerance}
            onChange={(e) => update('amountTolerance', e.target.value)}
            className="tabular-nums w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600"
          />
          <p className="mt-1 text-xs text-slate-500">
            Maximum absolute variance treated as matched (e.g. 0.00 for strict audit).
          </p>
        </div>
      </div>

      <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50/70 p-4">
        <p className="text-xs font-semibold uppercase tracking-wider text-slate-600">
          Rule Flags
        </p>

        {[
          {
            key: 'stripWhitespaceAndHyphens' as const,
            label: 'Strip spaces and hyphens from UTR',
            hint: 'Treats "HDFC-1234 5678" and "HDFC12345678" identically.',
          },
          {
            key: 'caseSensitiveUtr' as const,
            label: 'Case-sensitive UTR comparison',
            hint: 'Keep unchecked for standard NEFT/RTGS/IMPS uppercase matching.',
          },
          {
            key: 'detectDuplicates' as const,
            label: 'Flag duplicate UTR numbers',
            hint: 'Surface repeated references inside either Excel or Bank PDF.',
          },
          {
            key: 'includeUnmatchedRecords' as const,
            label: 'Include unmatched entries in report',
            hint: 'Show records present only in Excel or only in Bank PDF.',
          },
        ].map((item) => (
          <label
            key={item.key}
            className="flex cursor-pointer items-start gap-2.5 text-sm"
          >
            <input
              type="checkbox"
              checked={value[item.key]}
              onChange={(e) => update(item.key, e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-700 focus:ring-blue-600"
            />
            <span>
              <span className="block font-medium text-slate-800">{item.label}</span>
              <span className="block text-xs text-slate-500">{item.hint}</span>
            </span>
          </label>
        ))}
      </div>
    </div>
  );
}
