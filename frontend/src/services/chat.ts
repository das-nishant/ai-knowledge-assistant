import { authStorage } from './authStorage';
import { fetchPage } from './pagination';
import { api, API_BASE_URL, isPublicRoute } from './api';
import { sessionSignal } from './session';
import type { Conversation, ConversationDetail, CitationSource, SharedConversation } from '../types';

export interface ChatResponsePayload {
  response: string;
  conversation_id: number;
  title?: string;
  sources: CitationSource[];
}

async function postSseStream(
  path: string,
  body: Record<string, unknown>,
  onToken: (token: string) => void
): Promise<ChatResponsePayload> {
  const sessionId = authStorage.getItem('sessionId');
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  };
  if (sessionId) {
    headers['X-Session-ID'] = sessionId;
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: 'POST',
    credentials: 'include',
    headers,
    signal: sessionSignal(),
    body: JSON.stringify(body),
  });

  if (response.status === 401 && sessionId && sessionId === authStorage.getItem('sessionId')) {
    authStorage.removeItem('sessionId');
    authStorage.removeItem('user');
    if (!isPublicRoute()) {
      window.location.href = '/login';
    }
    throw new Error('Session expired. Please sign in again.');
  }

  if (!response.ok) {
    let detail = 'Failed to generate AI response';
    try {
      const errData = await response.json();
      if (typeof errData?.detail === 'string') {
        detail = errData.detail;
      }
    } catch {
      // Ignore JSON parse errors on non-JSON error responses
    }
    throw new Error(detail);
  }

  const reader = response.body?.getReader();
  if (!reader) {
    throw new Error('Streaming is not supported in this browser.');
  }

  const decoder = new TextDecoder();
  let buffer = '';
  let fullResponse = '';
  let finalPayload: ChatResponsePayload | null = null;

  const processEventBlock = (block: string) => {
    const dataLines = block
      .split('\n')
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trimStart());
    if (dataLines.length === 0) return;

    const payload = JSON.parse(dataLines.join('\n')) as
      | { type: 'token'; content: string }
      | { type: 'done'; conversation_id: number; title?: string; sources: CitationSource[] }
      | { type: 'error'; detail?: string };

    if (payload.type === 'token') {
      fullResponse += payload.content;
      onToken(payload.content);
    } else if (payload.type === 'done') {
      finalPayload = {
        response: fullResponse,
        conversation_id: payload.conversation_id,
        title: payload.title,
        sources: payload.sources ?? [],
      };
    } else if (payload.type === 'error') {
      throw new Error(payload.detail || 'Failed to generate AI response');
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split('\n\n');
    buffer = blocks.pop() ?? '';
    for (const block of blocks) {
      if (block.trim()) {
        processEventBlock(block);
      }
    }
  }

  if (buffer.trim()) {
    processEventBlock(buffer);
  }

  if (!finalPayload) {
    throw new Error('Stream ended unexpectedly. Please retry.');
  }

  return finalPayload;
}

export const chatService = {
  async sendMessage(
    message: string,
    conversationId?: number,
    documentId?: number,
    folder?: string
  ): Promise<ChatResponsePayload> {
    const response = await api.post<ChatResponsePayload>('/chat', {
      message,
      conversation_id: conversationId || null,
      document_id: documentId || null,
      folder: folder || null,
    });
    return response.data;
  },

  async streamMessage(
    message: string,
    options: {
      conversationId?: number;
      documentId?: number;
      folder?: string;
      onToken: (token: string) => void;
    }
  ): Promise<ChatResponsePayload> {
    return postSseStream(
      '/chat/stream',
      {
        message,
        conversation_id: options.conversationId || null,
        document_id: options.documentId || null,
        folder: options.folder || null,
      },
      options.onToken
    );
  },

  async streamRegenerateMessage(
    conversationId: number,
    options: {
      documentId?: number;
      folder?: string;
      onToken: (token: string) => void;
    }
  ): Promise<ChatResponsePayload> {
    return postSseStream(
      `/conversations/${conversationId}/regenerate/stream`,
      {
        document_id: options.documentId || null,
        folder: options.folder || null,
      },
      options.onToken
    );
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
    const { messages, total } = await this.getConversationDetail(conversationId);
    const seen = new Set(messages.map(message => message.id));
    const changed = () => new Error('Conversation changed during export. Please retry.');
    if (!Number.isSafeInteger(total) || total < messages.length || seen.size !== messages.length) {
      throw changed();
    }
    while (messages.length < total) {
      const older = await this.getConversationDetail(conversationId, messages.length);
      if (older.total !== total || !older.messages.length || messages.length + older.messages.length > total) {
        throw changed();
      }
      for (const message of older.messages) {
        if (seen.has(message.id)) throw changed();
        seen.add(message.id);
      }
      messages.unshift(...older.messages);
    }
    return messages;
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
    documentId?: number,
    folder?: string
  ): Promise<ChatResponsePayload> {
    const response = await api.post<ChatResponsePayload>(
      `/conversations/${conversationId}/regenerate`,
      { document_id: documentId || null, folder: folder || null }
    );
    return response.data;
  },

  async clearAllConversations(): Promise<{ message: string; deleted_count: number }> {
    const response = await api.delete<{ message: string; deleted_count: number }>('/conversations');
    return response.data;
  },

  async createShareLink(conversationId: number): Promise<{ conversation_id: number; share_token: string; share_path: string }> {
    const response = await api.post<{ conversation_id: number; share_token: string; share_path: string }>(
      `/conversations/${conversationId}/share`
    );
    return response.data;
  },

  async revokeShareLink(conversationId: number): Promise<void> {
    await api.delete(`/conversations/${conversationId}/share`);
  },

  async getSharedConversation(shareToken: string): Promise<SharedConversation> {
    const response = await api.get<SharedConversation>(`/shared/${encodeURIComponent(shareToken)}`);
    return response.data;
  },
};
