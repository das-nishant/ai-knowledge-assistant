import { authStorage } from './authStorage';
import { sessionSignal } from './session';
import axios from 'axios';

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

const PUBLIC_PATHS = ['/login', '/register', '/forgot-password', '/reset-password', '/verify-email'];

export function isPublicRoute(pathname = window.location.pathname): boolean {
  return PUBLIC_PATHS.includes(pathname) || pathname.startsWith('/share/');
}

export const api = axios.create({
  baseURL: API_BASE_URL,
  withCredentials: true,
});

api.interceptors.request.use((config) => {
  config.signal ??= sessionSignal();
  const sessionId = authStorage.getItem('sessionId');
  if (sessionId && !config.headers.has('X-Session-ID')) {
    config.headers['X-Session-ID'] = sessionId;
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
    if (error.response?.status === 429 && error.config?.url?.startsWith('/auth/') && data) {
      const seconds = Number(error.response.headers?.['retry-after']);
      if (Number.isSafeInteger(seconds) && seconds > 0 && typeof data === 'object') {
        data.detail = `Too many requests. Try again in ${seconds} ${seconds === 1 ? 'second' : 'seconds'}.`;
      }
    }
    const activeSessionId = authStorage.getItem('sessionId');
    if (activeSessionId && error.config?.headers?.['X-Session-ID'] === activeSessionId &&
        error.config?.url !== '/auth/login' && !error.config?.signal?.aborted && error.response?.status === 401) {
      authStorage.removeItem('sessionId');
      authStorage.removeItem('user');
      if (!isPublicRoute()) {
        window.location.href = '/login';
      }
    }
    return Promise.reject(error);
  }
);
