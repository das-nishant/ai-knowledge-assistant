import { fetchPage } from './pagination';
import { api } from './api';
import type { Conversation, ConversationDetail, CitationSource } from '../types';

export interface ChatResponsePayload {
  response: string;
  conversation_id: number;
  title?: string;
  sources: CitationSource[];
}

export const chatService = {
  async sendMessage(
    message: string,
    conversationId?: number,
    documentId?: number
  ): Promise<ChatResponsePayload> {
    const response = await api.post<ChatResponsePayload>('/chat', {
      message,
      conversation_id: conversationId || null,
      document_id: documentId || null,
    });
    return response.data;
  },

  getConversations(offset = 0, search = '') {
    return fetchPage<Conversation>('/conversations', offset, search);
  },

  async getConversationDetail(conversationId: number, offset = 0) {
    const { data, headers } = await api.get<ConversationDetail>(`/conversations/${conversationId}`, {
      params: { limit: 50, offset },
    });
    return { ...data, total: Number(headers['x-total-count'] ?? data.messages.length) };
  },

  async getFullConversation(conversationId: number) {
    const detail = await this.getConversationDetail(conversationId);
    while (detail.messages.length < detail.total) {
      const older = await this.getConversationDetail(conversationId, detail.messages.length);
      if (!older.messages.length) break;
      detail.messages.unshift(...older.messages);
    }
    return detail.messages;
  },

  async renameConversation(conversationId: number, title: string): Promise<Conversation> {
    const response = await api.patch<Conversation>(`/conversations/${conversationId}`, {
      title,
    });
    return response.data;
  },

  async deleteConversation(conversationId: number): Promise<void> {
    await api.delete(`/conversations/${conversationId}`);
  },

  async regenerateMessage(
    conversationId: number,
    documentId?: number
  ): Promise<ChatResponsePayload> {
    const response = await api.post<ChatResponsePayload>(
      `/conversations/${conversationId}/regenerate`,
      { document_id: documentId || null }
    );
    return response.data;
  },

  async clearAllConversations(): Promise<{ message: string; deleted_count: number }> {
    const response = await api.delete<{ message: string; deleted_count: number }>('/conversations');
    return response.data;
  },
};
