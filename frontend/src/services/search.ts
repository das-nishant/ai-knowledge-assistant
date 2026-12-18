import { api } from './api';

export interface DocumentSearchHit {
  id: number;
  filename: string;
  folder?: string | null;
  status: string;
  page_count: number;
}

export interface ConversationSearchHit {
  id: number;
  title: string;
  updated_at: string;
}

export interface MessageSearchHit {
  id: number;
  conversation_id: number;
  conversation_title: string;
  role: 'user' | 'assistant' | string;
  snippet: string;
  created_at: string;
}

export interface GlobalSearchResponse {
  documents: DocumentSearchHit[];
  conversations: ConversationSearchHit[];
  messages: MessageSearchHit[];
}

export const searchService = {
  async search(query: string, signal?: AbortSignal): Promise<GlobalSearchResponse> {
    const response = await api.get<GlobalSearchResponse>('/search', {
      params: { q: query },
      signal,
    });
    return response.data;
  },
};
