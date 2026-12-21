import { createContext, useCallback, useContext, useState } from 'react';
import { CheckCircle2, AlertCircle, AlertTriangle, Info, X } from 'lucide-react';
import { cn } from '@/utils/format';

export type ToastType = 'success' | 'error' | 'warning' | 'info';

interface ToastItem {
  id: string;
  type: ToastType;
  title: string;
  message?: string;
}

interface ToastContextValue {
  notify: (toast: Omit<ToastItem, 'id'>) => void;
  dismiss: (id: string) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

const STYLE_MAP: Record<ToastType, { wrap: string; icon: typeof Info; iconColor: string }> = {
  success: {
    wrap: 'border-emerald-200 bg-white text-slate-900',
    icon: CheckCircle2,
    iconColor: 'text-emerald-600',
  },
  error: {
    wrap: 'border-red-200 bg-white text-slate-900',
    icon: AlertCircle,
    iconColor: 'text-red-600',
  },
  warning: {
    wrap: 'border-amber-200 bg-white text-slate-900',
    icon: AlertTriangle,
    iconColor: 'text-amber-600',
  },
  info: {
    wrap: 'border-blue-200 bg-white text-slate-900',
    icon: Info,
    iconColor: 'text-blue-600',
  },
};

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const notify = useCallback(
    (toast: Omit<ToastItem, 'id'>) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      setToasts((prev) => [...prev.slice(-4), { ...toast, id }]);
      window.setTimeout(() => {
        dismiss(id);
      }, 5000);
    },
    [dismiss]
  );

  return (
    <ToastContext.Provider value={{ notify, dismiss }}>
      {children}
      <div
        aria-live="polite"
        aria-atomic="false"
        className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-full max-w-sm flex-col gap-2"
      >
        {toasts.map((toast) => {
          const style = STYLE_MAP[toast.type];
          const Icon = style.icon;
          return (
            <div
              key={toast.id}
              role="status"
              className={cn(
                'pointer-events-auto flex items-start gap-3 rounded-lg border px-4 py-3 shadow-lg',
                style.wrap
              )}
            >
              <Icon className={cn('mt-0.5 h-4 w-4 shrink-0', style.iconColor)} />
              <div className="min-w-0 flex-1">
                <p className="text-xs font-semibold text-navy-900">{toast.title}</p>
                {toast.message && (
                  <p className="mt-0.5 text-xs text-slate-600">{toast.message}</p>
                )}
              </div>
              <button
                type="button"
                onClick={() => dismiss(toast.id)}
                className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                aria-label="Dismiss notification"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    return { notify: () => {}, dismiss: () => {} };
  }
  return ctx;
}
