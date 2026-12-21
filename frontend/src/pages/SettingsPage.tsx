import { RefreshCw, Server, Shield, ScanText, SlidersHorizontal } from 'lucide-react';
import { PageHeader } from '@/components/common/PageHeader';
import { Card, CardBody, CardHeader } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { usePreferences } from '@/context/PreferencesContext';
import { useToast } from '@/context/ToastContext';
import { useSystemStatus } from '@/hooks/useSystemStatus';
import { API_BASE_URL } from '@/services/apiClient';
import type { CurrencyCode } from '@/types/api';

export function SettingsPage() {
  const { preferences, updatePreferences, resetPreferences } = usePreferences();
  const { notify } = useToast();
  const { health, capabilities, loading, error, refresh } = useSystemStatus();

  const saveAndNotify = (patch: Parameters<typeof updatePreferences>[0]) => {
    updatePreferences(patch);
    notify({
      type: 'success',
      title: 'Preference saved',
      message: 'Applied to future reconciliations and currency formatting.',
    });
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Settings"
        description="Configure currency display and reconciliation defaults, and inspect live backend upload limits and OCR status."
        actions={
          <Button
            variant="outline"
            size="md"
            onClick={() => void refresh()}
            disabled={loading}
          >
            <RefreshCw className={loading ? 'h-4 w-4 animate-spin' : 'h-4 w-4'} />
            Re-check Backend
          </Button>
        }
      />

      {/* Functional User Preferences */}
      <Card>
        <CardHeader className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <SlidersHorizontal className="h-4 w-4 text-blue-700" />
            <h2 className="text-sm font-semibold text-navy-900">
              Reconciliation &amp; Display Preferences
            </h2>
          </div>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              resetPreferences();
              notify({ type: 'info', title: 'Preferences reset to defaults' });
            }}
          >
            Reset Defaults
          </Button>
        </CardHeader>
        <CardBody className="grid grid-cols-1 gap-6 md:grid-cols-2">
          <div className="space-y-4">
            <div>
              <label
                htmlFor="pref-currency"
                className="mb-1 block text-xs font-semibold uppercase tracking-wider text-slate-600"
              >
                Currency Display
              </label>
              <select
                id="pref-currency"
                value={preferences.currency}
                onChange={(e) =>
                  saveAndNotify({ currency: e.target.value as CurrencyCode })
                }
                className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
              >
                <option value="INR">INR (₹) — Indian Rupee</option>
                <option value="USD">USD ($) — US Dollar</option>
                <option value="EUR">EUR (€) — Euro</option>
                <option value="GBP">GBP (£) — British Pound</option>
              </select>
            </div>

            <div>
              <label
                htmlFor="pref-tolerance"
                className="mb-1 block text-xs font-semibold uppercase tracking-wider text-slate-600"
              >
                Default Amount Tolerance
              </label>
              <input
                id="pref-tolerance"
                type="number"
                min="0"
                step="0.01"
                value={preferences.defaultAmountTolerance}
                onChange={(e) =>
                  updatePreferences({ defaultAmountTolerance: e.target.value })
                }
                className="tabular-nums h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
              />
            </div>
          </div>

          <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs">
            <label className="flex cursor-pointer items-center gap-2.5">
              <input
                type="checkbox"
                checked={preferences.defaultDetectDuplicates}
                onChange={(e) =>
                  saveAndNotify({ defaultDetectDuplicates: e.target.checked })
                }
                className="h-4 w-4 rounded border-slate-300 text-blue-700"
              />
              <span className="font-medium text-slate-800">
                Enable duplicate UTR detection by default
              </span>
            </label>
            <label className="flex cursor-pointer items-center gap-2.5">
              <input
                type="checkbox"
                checked={preferences.defaultAggregatePartialPayments}
                onChange={(e) =>
                  saveAndNotify({
                    defaultAggregatePartialPayments: e.target.checked,
                  })
                }
                className="h-4 w-4 rounded border-slate-300 text-blue-700"
              />
              <span className="font-medium text-slate-800">
                Aggregate partial payments sharing a UTR by default
              </span>
            </label>
            <label className="flex cursor-pointer items-center gap-2.5">
              <input
                type="checkbox"
                checked={preferences.defaultStripSeparators}
                onChange={(e) =>
                  saveAndNotify({ defaultStripSeparators: e.target.checked })
                }
                className="h-4 w-4 rounded border-slate-300 text-blue-700"
              />
              <span className="font-medium text-slate-800">
                Strip spaces and hyphens during UTR normalization
              </span>
            </label>
            <label className="flex cursor-pointer items-center gap-2.5">
              <input
                type="checkbox"
                checked={preferences.defaultCleanupSourceFiles}
                onChange={(e) =>
                  saveAndNotify({ defaultCleanupSourceFiles: e.target.checked })
                }
                className="h-4 w-4 rounded border-slate-300 text-blue-700"
              />
              <span className="font-medium text-slate-800">
                Auto-delete uploaded temp files immediately after completion
              </span>
            </label>
          </div>
        </CardBody>
      </Card>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader className="flex items-center gap-2">
            <Server className="h-4 w-4 text-blue-700" />
            <h2 className="text-sm font-semibold text-navy-900">API Connection</h2>
          </CardHeader>
          <CardBody className="space-y-3 text-sm">
            <div>
              <p className="text-xs font-medium text-slate-500">Base URL</p>
              <p className="mt-0.5 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-800">
                {API_BASE_URL}
              </p>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-600">Status</span>
              {loading ? (
                <Badge variant="neutral">Checking…</Badge>
              ) : error ? (
                <Badge variant="danger">Unreachable</Badge>
              ) : (
                <Badge variant="success">Connected</Badge>
              )}
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader className="flex items-center gap-2">
            <Shield className="h-4 w-4 text-emerald-700" />
            <h2 className="text-sm font-semibold text-navy-900">
              Upload Security Policy
            </h2>
          </CardHeader>
          <CardBody className="space-y-2.5 text-sm">
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <span className="text-slate-600">Excel Extensions</span>
              <span className="font-mono text-xs text-navy-900">
                {capabilities?.allowed_excel_extensions.join(', ') ?? '.xlsx, .xls, .csv'}
              </span>
            </div>
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <span className="text-slate-600">PDF Extensions</span>
              <span className="font-mono text-xs text-navy-900">
                {capabilities?.allowed_pdf_extensions.join(', ') ?? '.pdf'}
              </span>
            </div>
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <span className="text-slate-600">Max Upload Size</span>
              <span className="tabular-nums font-medium text-navy-900">
                {capabilities?.max_upload_size_mb ?? 25} MB
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-600">Permanent File Storage</span>
              <Badge variant="success">
                {capabilities?.persistent_storage_enabled ? 'Enabled' : 'Disabled'}
              </Badge>
            </div>
          </CardBody>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex items-center gap-2">
          <ScanText className="h-4 w-4 text-navy-800" />
          <h2 className="text-sm font-semibold text-navy-900">
            Backend Dependencies &amp; OCR Runtime
          </h2>
        </CardHeader>
        <CardBody>
          {!health ? (
            <p className="text-sm text-slate-500">
              {error
                ? 'Start the FastAPI backend to inspect live Python package versions and Tesseract OCR status.'
                : 'Loading runtime diagnostics…'}
            </p>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs font-semibold text-navy-900">
                    tesseract-ocr
                  </span>
                  <Badge variant={health.tesseract_ocr.available ? 'success' : 'warning'}>
                    {health.tesseract_ocr.available ? 'Installed' : 'Missing'}
                  </Badge>
                </div>
                <p className="mt-1 text-xs text-slate-600">
                  {health.tesseract_ocr.version || health.tesseract_ocr.note}
                </p>
              </div>
              {health.dependencies.map((dep) => (
                <div
                  key={dep.name}
                  className="rounded-lg border border-slate-200 bg-white p-3"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-semibold text-navy-900">
                      {dep.name}
                    </span>
                    <Badge variant={dep.available ? 'success' : 'warning'}>
                      {dep.available ? dep.version ?? 'OK' : 'Not Installed'}
                    </Badge>
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardBody>
      </Card>
    </div>
  );
}
