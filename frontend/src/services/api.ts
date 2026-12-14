import { sessionSignal } from './session';
import axios from 'axios';

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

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
    if (!error.config?.signal?.aborted && error.response && error.response.status === 401) {
      localStorage.removeItem('token');
      localStorage.removeItem('user');
      if (window.location.pathname !== '/login' && window.location.pathname !== '/register') {
        window.location.href = '/login';
      }
    }
    return Promise.reject(error);
  }
);
