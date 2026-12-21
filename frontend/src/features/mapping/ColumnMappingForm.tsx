import type { SourceColumnMapping } from '@/types/api';

interface ColumnMappingFormProps {
  title: string;
  subtitle: string;
  value: SourceColumnMapping;
  onChange: (next: SourceColumnMapping) => void;
  disabled?: boolean;
}

export function ColumnMappingForm({
  title,
  subtitle,
  value,
  onChange,
  disabled = false,
}: ColumnMappingFormProps) {
  const update = (field: keyof SourceColumnMapping, val: string) => {
    onChange({ ...value, [field]: val });
  };

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <h4 className="text-sm font-semibold text-navy-900">{title}</h4>
      <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>

      <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">
            UTR Reference Column <span className="text-red-600">*</span>
          </label>
          <input
            type="text"
            value={value.utrColumn}
            disabled={disabled}
            onChange={(e) => update('utrColumn', e.target.value)}
            placeholder="Populated after Phase 2 parsing"
            className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600 disabled:bg-slate-100 disabled:text-slate-500"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">
            Amount Column <span className="text-red-600">*</span>
          </label>
          <input
            type="text"
            value={value.amountColumn}
            disabled={disabled}
            onChange={(e) => update('amountColumn', e.target.value)}
            placeholder="Populated after Phase 2 parsing"
            className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600 disabled:bg-slate-100 disabled:text-slate-500"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">
            Transaction Date Column (optional)
          </label>
          <input
            type="text"
            value={value.dateColumn}
            disabled={disabled}
            onChange={(e) => update('dateColumn', e.target.value)}
            placeholder="Populated after Phase 2 parsing"
            className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600 disabled:bg-slate-100 disabled:text-slate-500"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">
            Description / Narration Column (optional)
          </label>
          <input
            type="text"
            value={value.descriptionColumn}
            disabled={disabled}
            onChange={(e) => update('descriptionColumn', e.target.value)}
            placeholder="Populated after Phase 2 parsing"
            className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600 disabled:bg-slate-100 disabled:text-slate-500"
          />
        </div>
      </div>
    </div>
  );
}
