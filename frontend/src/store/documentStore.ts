import { PAGE_SIZE } from '../services/pagination';
import { create } from 'zustand';
import type { Document, DocumentStats } from '../types';
import { documentService } from '../services/documents';

interface DocumentState {
  documents: Document[];
  offset: number;
  total: number;
  stats: DocumentStats | null;
  statsFailed: boolean;
  listFailed: boolean;
  hasLoaded: boolean;
  isLoading: boolean;
  isUploading: boolean;
  error: string | null;
  clearError: () => void;
  reset: () => void;
  fetchDocuments: (search?: string, offset?: number, all?: boolean) => Promise<void>;
  fetchStats: () => Promise<void>;
  uploadDocument: (file: File, folder?: string | null) => Promise<Document | null>;
  ingestUrl: (url: string, folder?: string | null) => Promise<Document | null>;
  updateDocumentFolder: (documentId: number, folder: string | null) => Promise<boolean>;
  deleteDocument: (documentId: number) => Promise<boolean>;
  reindexDocument: (documentId: number) => Promise<boolean>;
}

const POLL_INTERVAL_MS = 2500;

export const useDocumentStore = create<DocumentState>((set, get) => {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let session = 0;
  let revision = 0;
  let statsRequest = 0;
  let allDocuments = false;
  let activeSearch: string | undefined;

  // Only the latest read can commit. Keep its indexing updates but apply any
  // folder changes confirmed after the read began, including moves to root.
  let pendingMoves: Map<number, Document['folder']> | undefined;
  const mergeFolders = (items: Document[], moves: Map<number, Document['folder']>) =>
    items.map(doc => moves.has(doc.id) ? { ...doc, folder: moves.get(doc.id) } : doc);

  // One poller per session, also started when reloading a page during indexing.
  const scheduleRefresh = (delay = POLL_INTERVAL_MS) => {
    clearTimeout(timer);
    if (!get().documents.some((doc) => doc.status === 'processing')) return;
    const request = revision;
    timer = setTimeout(async () => {
      const moves = new Map<number, Document['folder']>();
      pendingMoves = moves;
      try {
        const page = await documentService.getDocuments(activeSearch, get().offset, allDocuments);
        if (request !== revision) return;
        set({ documents: mergeFolders(page.items, moves), total: page.total });
        void get().fetchStats();
      } catch {
        if (request !== revision) return;
      } finally {
        if (pendingMoves === moves) pendingMoves = undefined;
      }
      scheduleRefresh(Math.min(delay * 1.5, 15000));
    }, delay);
  };

  return {
    documents: [],
    offset: 0, total: 0,
    stats: null, statsFailed: false, listFailed: false,
    hasLoaded: false,
    isLoading: false,
    isUploading: false,
    error: null,

    clearError: () => set({ error: null }),

    reset: () => {
      session++;
      pendingMoves = undefined;
      ++revision;
      clearTimeout(timer);
      activeSearch = undefined;
      allDocuments = false;
      set({
        documents: [],
        offset: 0, total: 0,
        stats: null, statsFailed: false, listFailed: false,
        hasLoaded: false,
        isLoading: false,
        isUploading: false,
        error: null,
      });
    },

    fetchDocuments: async (search?: string, offset = 0, all = false) => {
      const request = ++revision;
      clearTimeout(timer);
      const moves = new Map<number, Document['folder']>();
      pendingMoves = moves;
      activeSearch = search;
      allDocuments = all;
      set({ isLoading: true, listFailed: false, error: null, hasLoaded: false });
      try {
        const page = await documentService.getDocuments(search, offset, all);
        if (request !== revision) return;
        if (!page.items.length && offset > 0) {
          return get().fetchDocuments(search, Math.max(0, offset - PAGE_SIZE), all);
        }
        set({ documents: mergeFolders(page.items, moves), total: page.total, offset, isLoading: false, hasLoaded: all });
        scheduleRefresh();
      } catch (err: any) {
        if (request !== revision) return;
        scheduleRefresh();
        set({
          listFailed: true,
          error: err.response?.data?.detail || 'Failed to fetch documents',
          isLoading: false,
        });
      } finally {
        if (pendingMoves === moves) pendingMoves = undefined;
      }
    },

    fetchStats: async () => {
      const request = ++statsRequest;
      const owner = session;
      try {
        const stats = await documentService.getStats();
        if (owner !== session || request !== statsRequest) return;
        set({ stats, statsFailed: false });
      } catch {
        if (owner === session && request === statsRequest) set({ stats: null, statsFailed: true });
      }
    },

    uploadDocument: async (file: File, folder?: string | null) => {
      const owner = session;
      set({ isUploading: true, error: null });
      try {
        const doc = await documentService.uploadDocument(file, folder);
        if (owner !== session) return null;
        await get().fetchDocuments(activeSearch, 0, allDocuments);
        if (owner !== session) return null;
        await get().fetchStats();
        if (owner !== session) return null;
        set({ isUploading: false, error: null });

        return doc;
      } catch (err: any) {
        if (owner !== session) return null;
        const detail = err.response?.data?.detail;
        let errorStr = 'Failed to upload document';
        if (typeof detail === 'string') {
          errorStr = detail;
        } else if (Array.isArray(detail) && detail.length > 0 && detail[0].msg) {
          errorStr = `${detail[0].msg} (${detail[0].loc?.join('.') || 'file'})`;
        }
        set({
          error: errorStr,
          isUploading: false,
        });
        return null;
      }
    },

    ingestUrl: async (url: string, folder?: string | null) => {
      const owner = session;
      set({ isUploading: true, error: null });
      try {
        const doc = await documentService.uploadFromUrl(url, folder);
        if (owner !== session) return null;
        await get().fetchDocuments(activeSearch, 0, allDocuments);
        if (owner !== session) return null;
        await get().fetchStats();
        if (owner !== session) return null;
        set({ isUploading: false, error: null });
        return doc;
      } catch (err: any) {
        if (owner !== session) return null;
        const detail = err.response?.data?.detail;
        set({
          error: typeof detail === 'string' ? detail : 'Failed to ingest URL',
          isUploading: false,
        });
        return null;
      }
    },

    updateDocumentFolder: async (documentId: number, folder: string | null) => {
      const owner = session;
      set({ error: null });
      try {
        const updated = await documentService.updateFolder(documentId, folder);
        if (owner !== session) return false;
        pendingMoves?.set(documentId, updated.folder);
        set((state) => ({
          documents: state.documents.map((d) => (d.id === documentId ? updated : d)),
        }));
        return true;
      } catch (err: any) {
        if (owner !== session) return false;
        set({
          error: typeof err.response?.data?.detail === 'string'
            ? err.response.data.detail : 'Failed to update folder',
        });
        return false;
      }
    },

    deleteDocument: async (documentId: number) => {
      const owner = session;
      try {
        await documentService.deleteDocument(documentId);
        if (owner !== session) return false;
        ++revision;
        set((state) => ({
          isLoading: false,
          documents: state.documents.filter((d) => d.id !== documentId),
        }));
        await get().fetchDocuments(activeSearch, get().offset, allDocuments);
        if (owner !== session) return false;
        await get().fetchStats();
        if (owner !== session) return false;
        return true;
      } catch (err: any) {
        if (owner !== session) return false;
        await get().fetchDocuments(activeSearch, get().offset, allDocuments);
        if (owner !== session) return false;
        set({ error: err.response?.data?.detail || 'Failed to delete document' });
        return false;
      }
    },

    reindexDocument: async (documentId: number) => {
      const owner = session;
      try {
        const updated = await documentService.reindexDocument(documentId);
        if (owner !== session) return false;
        set((state) => ({
          documents: state.documents.map((d) => (d.id === documentId ? updated : d)),
        }));
        await get().fetchStats();
        if (owner !== session) return false;
        return true;
      } catch (err: any) {
        if (owner !== session) return false;
        set({ error: err.response?.data?.detail || 'Failed to reindex document' });
        return false;
      }
    },
  };
});
