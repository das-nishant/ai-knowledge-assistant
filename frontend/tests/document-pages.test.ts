import { beforeEach, expect, it, vi } from 'vitest';
import { documentService } from '../src/services/documents';
import { fetchPage } from '../src/services/pagination';
import { endSession } from '../src/services/session';

vi.mock('../src/services/pagination', () => ({ fetchPage: vi.fn() }));
const fetch = vi.mocked(fetchPage);
const first = Array.from({ length: 100 }, (_, i) => ({ id: i + 1 }));
const page = (id: number, total = 101) => ({ items: [{ id }], total });
const load = () => documentService.getDocuments('Orbit', 0, true);

beforeEach(() => { fetch.mockReset(); });

it('keeps dashboard offsets and single-page loads cheap', async () => {
  fetch.mockResolvedValue(page(1, 1));
  await documentService.getDocuments('Orbit', 12);
  expect(fetch).toHaveBeenCalledWith('/documents', 12, 'Orbit');
  await load();
  expect(fetch).toHaveBeenCalledTimes(2);
});

it.each([
  ['overlap', page(100)],
  ['changed count', page(101, 102)],
  ['early end', { items: [], total: 101 }],
] as const)('restarts from zero on %s', async (_, broken) => {
  fetch.mockResolvedValueOnce({ items: first, total: 101 }).mockResolvedValueOnce(broken)
    .mockResolvedValueOnce(page(7, 1));
  expect(await load()).toEqual(page(7, 1));
  expect(fetch.mock.calls.map(call => call[1])).toEqual([0, 100, 0]);
});

it('requires stable IDs even after a same-count replacement', async () => {
  for (const id of [101, 102, 102]) {
    fetch.mockResolvedValueOnce({ items: first, total: 101 }).mockResolvedValueOnce(page(id));
  }
  const result = await load();
  expect(result.items.at(-1)?.id).toBe(102);
  expect(fetch).toHaveBeenCalledTimes(6);
});

it('rejects persistent duplicates without publishing partial results', async () => {
  fetch.mockResolvedValue({ items: [{ id: 1 }, { id: 1 }], total: 2 });
  await expect(load()).rejects.toThrow(/retry/);
  expect(fetch).toHaveBeenCalledTimes(4);
});

it('stops on session change before requesting another page', async () => {
  fetch.mockImplementationOnce(async () => {
    endSession();
    return { items: first, total: 101 };
  });
  await expect(load()).rejects.toThrow();
  expect(fetch).toHaveBeenCalledTimes(1);
});
