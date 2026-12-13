import { create } from 'zustand';
import type { Document, DocumentStats } from '../types';
import { documentService } from '../services/documents';
import { useChatStore } from './chatStore';

interface DocumentState {
  documents: Document[];
  stats: DocumentStats | null;
  hasLoaded: boolean;
  isLoading: boolean;
  isUploading: boolean;
  error: string | null;
  clearError: () => void;
  reset: () => void;
  fetchDocuments: (search?: string) => Promise<void>;
  fetchStats: () => Promise<void>;
  uploadDocument: (file: File) => Promise<Document | null>;
  deleteDocument: (documentId: number) => Promise<boolean>;
  reindexDocument: (documentId: number) => Promise<boolean>;
}

const POLL_INTERVAL_MS = 2500;
const MAX_POLL_ATTEMPTS = 24; // up to ~60s for large PDFs

export const useDocumentStore = create<DocumentState>((set, get) => {
  let session = 0;
  const timers = new Set<ReturnType<typeof setTimeout>>();
  const pollProcessingDocument = (documentId: number, attempt = 0) => {
    if (attempt >= MAX_POLL_ATTEMPTS) {
      set({ error: 'Indexing is taking longer than expected. Refresh to check progress.' });
      return;
    }

    const request = session;
    const timer = setTimeout(async () => {
      timers.delete(timer);
      try {
        const docs = await documentService.getDocuments();
        if (request !== session) return;
        const stats = await documentService.getStats();
        if (request !== session) return;
        set({ documents: docs, stats });

        const target = docs.find((d) => d.id === documentId);
        if (target && target.status === 'processing') {
          pollProcessingDocument(documentId, attempt + 1);
        }
      } catch {
        // Stop polling silently on network/auth interruption
      }
    }, POLL_INTERVAL_MS);
    timers.add(timer);
  };

  return {
    documents: [],
    stats: null,
    hasLoaded: false,
    isLoading: false,
    isUploading: false,
    error: null,

    clearError: () => set({ error: null }),

    reset: () => {
      session++;
      timers.forEach((timer) => clearTimeout(timer));
      timers.clear();
      set({
        documents: [],
        stats: null,
        hasLoaded: false,
        isLoading: false,
        isUploading: false,
        error: null,
      });
    },

    fetchDocuments: async (search?: string) => {
      const request = session;
      set({ isLoading: true, error: null });
      try {
        const docs = await documentService.getDocuments(search);
        if (request !== session) return;
        set({ documents: docs, isLoading: false, hasLoaded: !search });
      } catch (err: any) {
        if (request !== session) return;
        set({
          error: err.response?.data?.detail || 'Failed to fetch documents',
          isLoading: false,
        });
      }
    },

    fetchStats: async () => {
      const request = session;
      try {
        const stats = await documentService.getStats();
        if (request !== session) return;
        set({ stats });
      } catch {
        // ignore stats refresh error
      }
    },

    uploadDocument: async (file: File) => {
      const request = session;
      set({ isUploading: true, error: null });
      try {
        const doc = await documentService.uploadDocument(file);
        if (request !== session) return null;
        await get().fetchDocuments();
        if (request !== session) return null;
        await get().fetchStats();
        if (request !== session) return null;
        set({ isUploading: false, error: null });

        if (doc.status === 'processing') {
          pollProcessingDocument(doc.id);
        }

        return doc;
      } catch (err: any) {
        if (request !== session) return null;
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

    deleteDocument: async (documentId: number) => {
      const request = session;
      try {
        await documentService.deleteDocument(documentId);
        if (request !== session) return false;
        set((state) => ({
          documents: state.documents.filter((d) => d.id !== documentId),
        }));
        if (useChatStore.getState().selectedDocumentId === documentId) {
          useChatStore.getState().setSelectedDocumentId(null);
        }
        await get().fetchStats();
        if (request !== session) return false;
        return true;
      } catch (err: any) {
        if (request !== session) return false;
        set({ error: err.response?.data?.detail || 'Failed to delete document' });
        if (err.response?.status === 503 && err.response.data?.detail?.includes?.('Retry deletion')) {
          set((state) => ({
            documents: state.documents.map((doc) =>
              doc.id === documentId ? { ...doc, status: 'deleting' as const } : doc
            ),
          }));
        }
        return false;
      }
    },

    reindexDocument: async (documentId: number) => {
      const request = session;
      try {
        const updated = await documentService.reindexDocument(documentId);
        if (request !== session) return false;
        set((state) => ({
          documents: state.documents.map((d) => (d.id === documentId ? updated : d)),
        }));
        await get().fetchStats();
        if (request !== session) return false;
        return true;
      } catch (err: any) {
        if (request !== session) return false;
        set({ error: err.response?.data?.detail || 'Failed to reindex document' });
        return false;
      }
    },
  };
});
