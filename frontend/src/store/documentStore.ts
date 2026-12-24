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

  // Only the latest read can commit. Preserve fields changed by successful
  // mutations since that read started, without losing other server updates.
  type Changes = Partial<Pick<Document, 'folder' | 'status' | 'page_count'>>;
  let pendingChanges: Map<number, Changes> | undefined;
  const mergeChanges = (items: Document[], changes: Map<number, Changes>) =>
    items.map(doc => changes.has(doc.id) ? { ...doc, ...changes.get(doc.id) } : doc);

  const applyChanges = (id: number, patch: Changes) => {
    pendingChanges?.set(id, { ...pendingChanges.get(id), ...patch });
    set(state => ({
      documents: state.documents.map(doc => doc.id === id ? { ...doc, ...patch } : doc),
    }));
  };

  // One poller per session, also started when reloading a page during indexing.
  const scheduleRefresh = (delay = POLL_INTERVAL_MS) => {
    clearTimeout(timer);
    if (!get().documents.some((doc) => doc.status === 'processing')) return;
    const request = revision;
    timer = setTimeout(async () => {
      const changes = new Map<number, Changes>();
      pendingChanges = changes;
      try {
        const page = await documentService.getDocuments(activeSearch, get().offset, allDocuments);
        if (request !== revision) return;
        set(state => ({
          documents: mergeChanges(page.items, changes), total: page.total,
          listFailed: false, hasLoaded: allDocuments,
          error: state.error === savedWarning ? null : state.error,
        }));
        void get().fetchStats();
      } catch {
        if (request !== revision) return;
      } finally {
        if (pendingChanges === changes) pendingChanges = undefined;
      }
      scheduleRefresh(Math.min(delay * 1.5, 15000));
    }, delay);
  };

  const savedWarning = 'Document saved. Refresh the list to see it. No need to upload again.';
  const finishUpload = async (owner: number) => {
    await get().fetchDocuments(activeSearch, 0, allDocuments);
    if (owner !== session) return;
    if (get().listFailed) set({ error: savedWarning });
    await get().fetchStats();
    if (owner === session) set({ isUploading: false });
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
      pendingChanges = undefined;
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
      const changes = new Map<number, Changes>();
      pendingChanges = changes;
      activeSearch = search;
      allDocuments = all;
      set({ isLoading: true, listFailed: false, error: null, hasLoaded: false });
      try {
        const page = await documentService.getDocuments(search, offset, all);
        if (request !== revision) return;
        if (!page.items.length && offset > 0) {
          return get().fetchDocuments(search, Math.max(0, offset - PAGE_SIZE), all);
        }
        set({ documents: mergeChanges(page.items, changes), total: page.total, offset, isLoading: false, hasLoaded: all });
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
        if (pendingChanges === changes) pendingChanges = undefined;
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
        await finishUpload(owner);
        return owner === session ? doc : null;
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
        await finishUpload(owner);
        return owner === session ? doc : null;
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
        applyChanges(documentId, { folder: updated.folder });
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
        applyChanges(documentId, { status: updated.status, page_count: updated.page_count });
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
