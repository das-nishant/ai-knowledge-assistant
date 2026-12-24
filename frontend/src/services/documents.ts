import { sessionSignal } from './session';
import { fetchPage } from './pagination';
import { api } from './api';
import type { Document, DocumentStats } from '../types';

export interface DocumentSummary {
  document_id: number;
  filename: string;
  summary: string;
}

const LIBRARY_PAGE_SIZE = 100;

async function readLibrary(search: string | undefined, signal: AbortSignal) {
  const items: Document[] = [];
  const seen = new Set<number>();
  let total: number | undefined;
  do {
    signal.throwIfAborted();
    const page = await fetchPage<Document>('/documents', items.length, search, LIBRARY_PAGE_SIZE);
    signal.throwIfAborted();
    total ??= page.total;
    if (!Number.isSafeInteger(total) || total < 0 || page.total !== total ||
        page.items.length !== Math.min(LIBRARY_PAGE_SIZE, total - items.length)) return null;
    for (const doc of page.items) {
      if (seen.has(doc.id)) return null;
      seen.add(doc.id);
      items.push(doc);
    }
  } while (items.length < total);
  return { items, total };
}

export const documentService = {
  async getDocuments(search?: string, offset = 0, all = false) {
    if (!all) return fetchPage<Document>('/documents', offset, search);

    // A concurrent insertion and deletion can leave the total unchanged.
    // Require matching ordered IDs across two complete multi-page reads.
    const signal = sessionSignal();
    let previous: number[] | undefined;
    for (let attempt = 0; attempt < 4; attempt++) {
      const page = await readLibrary(search, signal);
      if (page && (page.total <= LIBRARY_PAGE_SIZE ||
          (previous?.length === page.total && page.items.every((doc, i) => previous?.[i] === doc.id)))) {
        return page;
      }
      previous = page?.items.map(doc => doc.id);
    }
    throw new Error('Document list changed during loading. Please retry.');
  },

  async getStats(): Promise<DocumentStats> {
    const response = await api.get<DocumentStats>('/documents/stats');
    return response.data;
  },

  async uploadDocument(file: File, folder?: string | null): Promise<Document> {
    const formData = new FormData();
    formData.append('file', file);
    if (folder && folder.trim()) {
      formData.append('folder', folder.trim());
    }

    const response = await api.post<Document>('/documents/upload', formData);
    return response.data;
  },

  async uploadFromUrl(url: string, folder?: string | null): Promise<Document> {
    const response = await api.post<Document>('/documents/from-url', {
      url,
      folder: folder?.trim() || null,
    });
    return response.data;
  },

  async updateFolder(documentId: number, folder: string | null): Promise<Document> {
    const response = await api.patch<Document>(`/documents/${documentId}/folder`, {
      folder: folder?.trim() || null,
    });
    return response.data;
  },

  async generateSummary(documentId: number): Promise<DocumentSummary> {
    const response = await api.post<DocumentSummary>(`/documents/${documentId}/summary`);
    return response.data;
  },

  async deleteDocument(documentId: number): Promise<void> {
    await api.delete(`/documents/${documentId}`);
  },

  async reindexDocument(documentId: number): Promise<Document> {
    const response = await api.post<Document>(`/documents/${documentId}/reindex`);
    return response.data;
  },
};
