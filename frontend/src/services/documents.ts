import { fetchPage } from './pagination';
import { api } from './api';
import type { Document, DocumentStats } from '../types';

export interface DocumentSummary {
  document_id: number;
  filename: string;
  summary: string;
}

export const documentService = {
  async getDocuments(search?: string, offset = 0, all = false) {
    const page = await fetchPage<Document>('/documents', offset, search, all ? 100 : undefined);
    // The chat selector needs every option even when the library spans several pages.
    if (all) {
      while (page.items.length < page.total) {
        const next = await fetchPage<Document>('/documents', page.items.length, search, 100);
        if (!next.items.length) break;
        page.items.push(...next.items);
      }
    }
    return page;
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
