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
  const pollProcessingDocument = (documentId: number, attempt = 0) => {
    if (attempt >= MAX_POLL_ATTEMPTS) return;

    setTimeout(async () => {
      try {
        const docs = await documentService.getDocuments();
        const stats = await documentService.getStats();
        set({ documents: docs, stats });

        const target = docs.find((d) => d.id === documentId);
        if (target && target.status === 'processing') {
          pollProcessingDocument(documentId, attempt + 1);
        }
      } catch {
        // Stop polling silently on network/auth interruption
      }
    }, POLL_INTERVAL_MS);
  };

  return {
    documents: [],
    stats: null,
    hasLoaded: false,
    isLoading: false,
    isUploading: false,
    error: null,

    clearError: () => set({ error: null }),

    reset: () =>
      set({
        documents: [],
        stats: null,
        hasLoaded: false,
        isLoading: false,
        isUploading: false,
        error: null,
      }),

    fetchDocuments: async (search?: string) => {
      set({ isLoading: true, error: null });
      try {
        const docs = await documentService.getDocuments(search);
        set({ documents: docs, isLoading: false, hasLoaded: !search });
      } catch (err: any) {
        set({
          error: err.response?.data?.detail || 'Failed to fetch documents',
          isLoading: false,
        });
      }
    },

    fetchStats: async () => {
      try {
        const stats = await documentService.getStats();
        set({ stats });
      } catch {
        // ignore stats refresh error
      }
    },

    uploadDocument: async (file: File) => {
      set({ isUploading: true, error: null });
      try {
        const doc = await documentService.uploadDocument(file);
        await get().fetchDocuments();
        await get().fetchStats();
        set({ isUploading: false, error: null });

        if (doc.status === 'processing') {
          pollProcessingDocument(doc.id);
        }

        return doc;
      } catch (err: any) {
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
      try {
        await documentService.deleteDocument(documentId);
        set((state) => ({
          documents: state.documents.filter((d) => d.id !== documentId),
        }));
        if (useChatStore.getState().selectedDocumentId === documentId) {
          useChatStore.getState().setSelectedDocumentId(null);
        }
        await get().fetchStats();
        return true;
      } catch (err: any) {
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
      try {
        const updated = await documentService.reindexDocument(documentId);
        set((state) => ({
          documents: state.documents.map((d) => (d.id === documentId ? updated : d)),
        }));
        await get().fetchStats();
        return true;
      } catch (err: any) {
        set({ error: err.response?.data?.detail || 'Failed to reindex document' });
        return false;
      }
    },
  };
});
