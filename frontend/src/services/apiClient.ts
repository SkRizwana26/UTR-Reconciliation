import axios, { AxiosError } from 'axios';
import type { ApiResponse } from '@/types/api';

const baseURL =
  import.meta.env.VITE_API_BASE_URL?.trim() || 'http://127.0.0.1:8001/api/v1';

export const apiClient = axios.create({
  baseURL,
  timeout: 15000,
  headers: {
    Accept: 'application/json',
  },
});

/** Extract a clean human-readable error message from an Axios/FastAPI response. */
export function extractApiErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const axiosErr = err as AxiosError<ApiResponse<unknown>>;
    const apiMessage =
      axiosErr.response?.data?.error?.message || axiosErr.response?.data?.message;
    if (apiMessage) return apiMessage;
    if (axiosErr.code === 'ERR_NETWORK') {
      return 'Unable to reach the backend API. Confirm the FastAPI server is running.';
    }
    return axiosErr.message;
  }
  if (err instanceof Error) return err.message;
  return 'An unexpected error occurred.';
}

export const API_BASE_URL = baseURL;
export const API_DOCS_URL = baseURL.replace(/\/api\/v1\/?$/, '') + '/docs';
