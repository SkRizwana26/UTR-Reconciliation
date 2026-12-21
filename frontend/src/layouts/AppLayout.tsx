import { useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  LayoutDashboard,
  FilePlus2,
  History,
  FileBarChart2,
  Settings,
  HelpCircle,
  Menu,
  X,
  ShieldCheck,
  ChevronRight,
  CircleDot,
  UserCheck,
  Database,
} from 'lucide-react';
import { cn } from '@/utils/format';
import { useSystemStatus } from '@/hooks/useSystemStatus';

interface NavItem {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  breadcrumb: string;
}

const NAV_ITEMS: NavItem[] = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, breadcrumb: 'Dashboard' },
  {
    to: '/reconciliations/new',
    label: 'New Reconciliation',
    icon: FilePlus2,
    breadcrumb: 'New Reconciliation',
  },
  {
    to: '/history',
    label: 'Reconciliation History',
    icon: History,
    breadcrumb: 'Reconciliation History',
  },
  {
    to: '/mismatched-utrs',
    label: 'Permanent Mismatch UTRs',
    icon: Database,
    breadcrumb: 'Permanent Mismatch UTRs',
  },
  { to: '/reports', label: 'Reports', icon: FileBarChart2, breadcrumb: 'Reports' },
  { to: '/settings', label: 'Settings', icon: Settings, breadcrumb: 'Settings' },
  {
    to: '/help',
    label: 'Help & Documentation',
    icon: HelpCircle,
    breadcrumb: 'Help & Documentation',
  },
];

export function AppLayout() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const location = useLocation();
  const { health, loading, error } = useSystemStatus();

  const activeNav =
    NAV_ITEMS.find((item) =>
      item.to === '/'
        ? location.pathname === '/'
        : location.pathname.startsWith(item.to)
    ) ?? NAV_ITEMS[0];

  const apiStatusLabel = loading
    ? 'Checking API…'
    : error
      ? 'API Offline'
      : health?.status === 'healthy'
        ? 'API Connected'
        : 'API Degraded';

  const apiStatusDotClass = loading
    ? 'text-slate-400'
    : error
      ? 'text-red-500'
      : health?.status === 'healthy'
        ? 'text-emerald-500'
        : 'text-amber-500';

  const sidebarContent = (
    <div className="flex h-full flex-col bg-navy-900 text-slate-200">
      {/* Brand mark */}
      <div className="flex h-16 items-center justify-between border-b border-navy-800 px-5">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-blue-600 text-white">
            <ShieldCheck className="h-5 w-5" aria-hidden="true" />
          </div>
          <div className="leading-tight">
            <p className="text-sm font-semibold tracking-tight text-white">
              UTR Reconcile
            </p>
            <p className="text-[11px] text-slate-400">Financial Control</p>
          </div>
        </div>
        <button
          type="button"
          className="rounded-md p-1 text-slate-400 hover:bg-navy-800 hover:text-white lg:hidden"
          onClick={() => setSidebarOpen(false)}
          aria-label="Close navigation menu"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      {/* Navigation */}
      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4" aria-label="Main Navigation">
        <p className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Workspace
        </p>
        {NAV_ITEMS.slice(0, 5).map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              onClick={() => setSidebarOpen(false)}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors',
                  isActive
                    ? 'bg-blue-700 text-white'
                    : 'text-slate-300 hover:bg-navy-800 hover:text-white'
                )
              }
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{item.label}</span>
            </NavLink>
          );
        })}

        <p className="mb-2 mt-6 px-3 pt-4 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Administration
        </p>
        {NAV_ITEMS.slice(5).map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              onClick={() => setSidebarOpen(false)}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors',
                  isActive
                    ? 'bg-blue-700 text-white'
                    : 'text-slate-300 hover:bg-navy-800 hover:text-white'
                )
              }
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{item.label}</span>
            </NavLink>
          );
        })}
      </nav>

      {/* Bottom environment footer */}
      <div className="border-t border-navy-800 px-4 py-3 text-xs text-slate-400">
        <div className="flex items-center justify-between">
          <span>Foundation Build</span>
          <span className="font-mono text-slate-300">
            v{health?.version ?? '0.1.0'}
          </span>
        </div>
        <div className="mt-1 flex items-center gap-1.5 text-[11px]">
          <CircleDot className={cn('h-3.5 w-3.5', apiStatusDotClass)} />
          <span>{apiStatusLabel}</span>
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-slate-50">
      {/* Desktop sidebar */}
      <aside className="hidden w-64 shrink-0 border-r border-navy-800 lg:fixed lg:inset-y-0 lg:flex lg:flex-col">
        {sidebarContent}
      </aside>

      {/* Mobile sidebar drawer */}
      {sidebarOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden" role="dialog" aria-modal="true">
          <div
            className="fixed inset-0 bg-navy-950/60"
            onClick={() => setSidebarOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative z-50 flex w-64 max-w-[80vw] flex-col">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main area */}
      <div className="flex min-w-0 flex-1 flex-col lg:pl-64">
        {/* Top header */}
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b border-slate-200 bg-white px-4 sm:px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-slate-200 text-slate-600 hover:bg-slate-50 lg:hidden"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open navigation menu"
            >
              <Menu className="h-5 w-5" />
            </button>

            {/* Breadcrumbs */}
            <nav
              aria-label="Breadcrumb"
              className="flex min-w-0 items-center gap-1.5 text-sm text-slate-500"
            >
              <span className="hidden truncate sm:inline">UTR Reconciliation</span>
              <ChevronRight className="hidden h-4 w-4 shrink-0 text-slate-400 sm:inline" />
              <span className="truncate font-medium text-navy-900">
                {activeNav.breadcrumb}
              </span>
            </nav>
          </div>

          {/* Right status & profile area */}
          <div className="flex items-center gap-3">
            <div
              className="hidden items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 sm:flex"
              title={error || 'Live FastAPI backend connectivity'}
            >
              <CircleDot className={cn('h-3.5 w-3.5', apiStatusDotClass)} />
              <span>{apiStatusLabel}</span>
            </div>

            <div className="h-6 w-px bg-slate-200" aria-hidden="true" />

            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-full border border-slate-200 bg-navy-900 text-white">
                <UserCheck className="h-4 w-4" aria-hidden="true" />
              </div>
              <div className="hidden text-left leading-tight md:block">
                <p className="text-xs font-semibold text-navy-900">Local Operator</p>
                <p className="text-[11px] text-slate-500">Auth scheduled</p>
              </div>
            </div>
          </div>
        </header>

        {/* Page content */}
        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <Outlet />
        </main>

        {/* Footer */}
        <footer className="border-t border-slate-200 bg-white px-4 py-3 text-xs text-slate-500 sm:px-6 lg:px-8">
          <div className="mx-auto flex max-w-7xl flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
            <span>
              Ephemeral file handling enabled — uploaded financial files are not stored permanently by default.
            </span>
            <span>Foundation Architecture · Phase 1</span>
          </div>
        </footer>
      </div>
    </div>
  );
}