import { afterEach, expect, it, vi } from 'vitest';
import { useDocumentStore } from '../src/store/documentStore';
import { documentService } from '../src/services/documents';
import type { Document, DocumentStats } from '../src/types';

const state = useDocumentStore.getState;
afterEach(() => {
  state().reset();
  vi.restoreAllMocks();
});

it.each(['file', 'url'])('keeps a saved %s distinct from a failed list refresh', async source => {
  const doc = { id: 8, status: 'indexed' } as Document;
  const upload = vi.spyOn(documentService, 'uploadDocument').mockResolvedValue(doc);
  const ingest = vi.spyOn(documentService, 'uploadFromUrl').mockResolvedValue(doc);
  vi.spyOn(documentService, 'getStats').mockResolvedValue({} as DocumentStats);
  vi.spyOn(documentService, 'getDocuments')
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce({ items: [doc], total: 1 });

  const saved = source === 'file'
    ? await state().uploadDocument({} as File)
    : await state().ingestUrl('https://example.org');
  expect(saved).toEqual(doc);
  expect(state()).toMatchObject({ listFailed: true, isUploading: false });
  expect(state().error).toContain('Document saved');

  await state().fetchDocuments(undefined, 0, true);
  expect(state()).toMatchObject({ listFailed: false, error: null, documents: [doc] });
  expect(upload.mock.calls.length + ingest.mock.calls.length).toBe(1);
});
