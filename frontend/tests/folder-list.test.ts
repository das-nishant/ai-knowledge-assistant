import { expect, it, vi } from 'vitest';
import { useDocumentStore } from '../src/store/documentStore';
import { documentService } from '../src/services/documents';

it('keeps moves during list refresh and polling without discarding indexing changes', async () => {
  vi.useFakeTimers();
  const state = useDocumentStore.getState;
  const old = { id: 7, folder: 'Old', status: 'processing' };
  const page = Promise.withResolvers<any>();
  const poll = Promise.withResolvers<any>();
  vi.spyOn(documentService, 'getDocuments').mockReturnValueOnce(page.promise).mockReturnValueOnce(poll.promise);
  vi.spyOn(documentService, 'updateFolder').mockImplementation(async (_, folder) => ({ ...old, folder }) as any);
  vi.spyOn(documentService, 'getStats').mockResolvedValue({} as any);
  try {
    useDocumentStore.setState({ documents: [old] as any });
    const loading = state().fetchDocuments();
    await state().updateDocumentFolder(7, 'New');
    page.resolve({ items: [old], total: 1 });
    await loading;
    expect(state().documents[0].folder).toBe('New');
    await vi.advanceTimersByTimeAsync(2500);
    await state().updateDocumentFolder(7, null);
    poll.resolve({ items: [{ ...old, folder: 'New', status: 'indexed' }], total: 1 });
    await vi.advanceTimersByTimeAsync(0);
    expect(state().documents[0]).toMatchObject({ folder: null, status: 'indexed' });
  } finally {
    state().reset();
    vi.useRealTimers();
  }
});
