import { expect, it, vi } from 'vitest';
import { useDocumentStore } from '../src/store/documentStore';
import { documentService } from '../src/services/documents';

it.each(['list', 'poll'])('preserves reindex results across a delayed %s', async mode => {
  vi.useFakeTimers();
  const state = useDocumentStore.getState;
  const old = { id: 1, status: 'failed', page_count: 0, folder: 'Old' };
  const pending = Promise.withResolvers<any>();
  const read = vi.spyOn(documentService, 'getDocuments');
  vi.spyOn(documentService, 'getStats').mockResolvedValue({} as any);
  vi.spyOn(documentService, 'reindexDocument').mockResolvedValue({ ...old, status: 'indexed', page_count: 8 } as any);
  vi.spyOn(documentService, 'updateFolder').mockResolvedValue({ ...old, folder: 'New' } as any);
  try {
    let loading;
    if (mode === 'poll') {
      read.mockResolvedValueOnce({ items: [old, { id: 2, status: 'processing' }], total: 2 } as any);
      await state().fetchDocuments();
      read.mockReturnValueOnce(pending.promise);
      await vi.advanceTimersByTimeAsync(2500);
    } else {
      read.mockReturnValueOnce(pending.promise);
      loading = state().fetchDocuments();
    }
    await state().reindexDocument(1);
    await state().updateDocumentFolder(1, 'New');
    pending.resolve({ items: [old, { id: 2, status: 'indexed' }], total: 2 });
    await loading;
    await vi.advanceTimersByTimeAsync(0);
    expect(state().documents).toMatchObject([
      { id: 1, status: 'indexed', page_count: 8, folder: 'New' }, { id: 2, status: 'indexed' },
    ]);
  } finally {
    state().reset();
    vi.restoreAllMocks();
    vi.useRealTimers();
  }
});
