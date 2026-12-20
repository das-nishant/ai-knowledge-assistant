import { sessionSignal } from './session';
import axios from 'axios';

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

const PUBLIC_PATHS = ['/login', '/register', '/forgot-password', '/reset-password', '/verify-email'];

export function isPublicRoute(pathname = window.location.pathname): boolean {
  return PUBLIC_PATHS.includes(pathname) || pathname.startsWith('/share/');
}

export const api = axios.create({
  baseURL: API_BASE_URL,
});

api.interceptors.request.use((config) => {
  config.signal ??= sessionSignal();
  const token = localStorage.getItem('token');
  if (token && config.headers) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
}, (error) => {
  return Promise.reject(error);
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    // FastAPI reports validation failures as an array of field errors.
    // Keep the UI contract consistent with ordinary HTTPException strings.
    const data = error.response?.data;
    if (data?.detail && typeof data.detail !== 'string') {
      const messages = Array.isArray(data.detail)
        ? data.detail.flatMap((issue: unknown) => {
            if (!issue || typeof issue !== 'object' || !('msg' in issue) || typeof issue.msg !== 'string') return [];
            const field = 'loc' in issue && Array.isArray(issue.loc) ? issue.loc.at(-1) : null;
            return [typeof field === 'string' ? field + ': ' + issue.msg : issue.msg];
          })
        : [];
      data.detail = messages.join(' ') || 'Please check the submitted information.';
    }
    const activeToken = localStorage.getItem('token');
    if (activeToken && error.config?.headers?.Authorization === `Bearer ${activeToken}` &&
        error.config?.url !== '/auth/login' && !error.config?.signal?.aborted && error.response?.status === 401) {
      localStorage.removeItem('token');
      localStorage.removeItem('user');
      if (!isPublicRoute()) {
        window.location.href = '/login';
      }
    }
    return Promise.reject(error);
  }
);
