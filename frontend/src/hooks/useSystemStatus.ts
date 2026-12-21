import { useCallback, useEffect, useState } from 'react';
import { fetchCapabilities, fetchHealth } from '@/services/reconciliationApi';
import { extractApiErrorMessage } from '@/services/apiClient';
import type { CapabilitiesData, HealthData } from '@/types/api';

export interface SystemStatusState {
  health: HealthData | null;
  capabilities: CapabilitiesData | null;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
}

/** Fetch live backend health and capability metadata with graceful offline handling. */
export function useSystemStatus(): SystemStatusState {
  const [health, setHealth] = useState<HealthData | null>(null);
  const [capabilities, setCapabilities] = useState<CapabilitiesData | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [healthRes, capRes] = await Promise.all([
        fetchHealth(),
        fetchCapabilities(),
      ]);
      setHealth(healthRes.data);
      setCapabilities(capRes.data);
    } catch (err) {
      setHealth(null);
      setCapabilities(null);
      setError(extractApiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return { health, capabilities, loading, error, refresh };
}
