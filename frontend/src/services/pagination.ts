import { api } from './api';

export const PAGE_SIZE = 12;

export async function fetchPage<T>(url: string, offset = 0, search = '', limit = PAGE_SIZE) {
  const { data, headers } = await api.get<T[]>(url, {
    params: { offset, limit, search: search || undefined },
  });
  return { items: data, total: Number(headers['x-total-count'] ?? data.length) };
}
