import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { PreferencesProvider } from '@/context/PreferencesContext';
import { ToastProvider } from '@/context/ToastContext';
import { AppLayout } from '@/layouts/AppLayout';
import { DashboardPage } from '@/pages/DashboardPage';
import { NewReconciliationPage } from '@/pages/NewReconciliationPage';
import { HistoryPage } from '@/pages/HistoryPage';
import { MismatchedUtrsPage } from '@/pages/MismatchedUtrsPage';
import { ReportsPage } from '@/pages/ReportsPage';
import { SettingsPage } from '@/pages/SettingsPage';
import { HelpPage } from '@/pages/HelpPage';

export function App() {
  return (
    <PreferencesProvider>
      <ToastProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<AppLayout />}>
              <Route index element={<DashboardPage />} />
              <Route path="reconciliations/new" element={<NewReconciliationPage />} />
              <Route
                path="reconciliations/:sessionId"
                element={<NewReconciliationPage />}
              />
              <Route path="history" element={<HistoryPage />} />
              <Route path="mismatched-utrs" element={<MismatchedUtrsPage />} />
              <Route path="reports" element={<ReportsPage />} />
              <Route path="settings" element={<SettingsPage />} />
              <Route path="help" element={<HelpPage />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </ToastProvider>
    </PreferencesProvider>
  );
}

export default App;