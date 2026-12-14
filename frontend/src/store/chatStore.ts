import { create } from 'zustand';
import { Conversation, Message } from '../types';
import { chatService } from '../services/chat';

interface ChatState {
  conversations: Conversation[];
  conversationCount: number;
  hasOlder: boolean;
  loadOlder: () => Promise<void>;
  currentConversationId: number | null;
  currentTitle: string | null;
  messages: Message[];
  selectedDocumentId: number | null;
  isLoadingConversations: boolean;
  isLoadingMessages: boolean;
  isSending: boolean;
  error: string | null;
  failedPrompt: string | null;

  clearError: () => void;
  setSelectedDocumentId: (docId: number | null) => void;
  fetchConversations: () => Promise<void>;
  selectConversation: (conversationId: number) => Promise<void>;
  startNewChat: () => void;
  sendMessage: (prompt: string) => Promise<boolean | undefined>;
  regenerateLastMessage: () => Promise<void>;
  renameConversation: (conversationId: number, title: string) => Promise<void>;
  deleteConversation: (conversationId: number) => Promise<void>;
  clearAllConversations: () => void;
}

// Invalidate pending results even when the same conversation is reopened.
let view = 0;
let list = 0;
let session = 0;

export const useChatStore = create<ChatState>((set, get) => ({
  conversations: [],
  conversationCount: 0,
  hasOlder: false,
  currentConversationId: null,
  currentTitle: null,
  messages: [],
  selectedDocumentId: null,
  isLoadingConversations: false,
  isLoadingMessages: false,
  isSending: false,
  failedPrompt: null,
  error: null,

  clearError: () => set({ failedPrompt: null, error: null }),

  setSelectedDocumentId: (docId: number | null) => set({ selectedDocumentId: docId }),

  fetchConversations: async () => {
    const request = ++list;
    set({ isLoadingConversations: true });
    try {
      const convs = await chatService.getConversations();
      if (request !== list) return;
      set({ conversations: convs.items, conversationCount: convs.total, isLoadingConversations: false });
    } catch (err: any) {
      if (request !== list) return;
      set({
        error: err.response?.data?.detail || 'Failed to load conversations',
        isLoadingConversations: false,
      });
    }
  },

  selectConversation: async (conversationId: number) => {
    const request = ++view;
    set({ currentConversationId: conversationId, hasOlder: false, messages: [], currentTitle: null, isSending: false, isLoadingMessages: true, failedPrompt: null, error: null });
    try {
      const detail = await chatService.getConversationDetail(conversationId);
      if (request !== view) return;
      set({
        currentTitle: detail.title,
        messages: detail.messages,
        hasOlder: detail.total > detail.messages.length,
        isLoadingMessages: false,
      });
    } catch (err: any) {
      if (request !== view) return;
      set({
        currentConversationId: null,
        error: err.response?.data?.detail || 'Failed to load conversation messages',
        isLoadingMessages: false,
      });
    }
  },

  loadOlder: async () => {
    const { currentConversationId, messages, isSending, isLoadingMessages, hasOlder } = get();
    if (!currentConversationId || !hasOlder || isLoadingMessages || isSending) return;
    const request = view;
    set({ isLoadingMessages: true });
    try {
      const page = await chatService.getConversationDetail(currentConversationId, messages.length);
      if (request !== view) return;
      const ids = new Set(messages.map((message) => message.id));
      const earlier = page.messages.filter((message) => !ids.has(message.id));
      const combined = [...earlier, ...messages];
      set({ messages: combined, isLoadingMessages: false,
        hasOlder: earlier.length > 0 && combined.length < page.total });
    } catch {
      if (request === view) set({ isLoadingMessages: false, error: 'Could not load earlier messages.' });
    }
  },

  startNewChat: () => {
    view++;
    set({
      isLoadingMessages: false,
      isSending: false,
      currentConversationId: null,
      hasOlder: false,
      currentTitle: 'New Conversation',
      messages: [],
      failedPrompt: null,
      error: null,
    });
  },

  sendMessage: async (prompt: string) => {
    const request = view;
    const { currentConversationId, selectedDocumentId, messages } = get();

    if (get().isSending || get().isLoadingMessages) return;
    const tempUserMsg: Message = {
      id: Date.now(),
      role: 'user',
      content: prompt,
      created_at: new Date().toISOString(),
    };

    set({
      messages: [...messages, tempUserMsg],
      isSending: true,
      failedPrompt: null,
      error: null,
    });

    try {
      const res = await chatService.sendMessage(
        prompt,
        currentConversationId || undefined,
        selectedDocumentId || undefined
      );
      if (request !== view) return;
      const assistantMsg: Message = {
        id: Date.now() + 1,
        role: 'assistant',
        content: res.response,
        sources: res.sources,
        created_at: new Date().toISOString(),
      };

      set((state) => ({
        currentConversationId: res.conversation_id,
        currentTitle: res.title || state.currentTitle,
        messages: [...state.messages, assistantMsg],
        isSending: false,
      }));

      void get().fetchConversations();
      return true;
    } catch (err: any) {
      if (request !== view) return;
      const detail = err.response?.data?.detail;
      set({
        messages,
        failedPrompt: prompt,
        error: typeof detail === 'string' ? detail : 'Failed to generate AI response',
        isSending: false,
      });
      return false;
    }
  },

  regenerateLastMessage: async () => {
    const request = view;
    const { currentConversationId, selectedDocumentId, messages, isSending } = get();
    if (!currentConversationId || isSending || get().isLoadingMessages) return;

    const lastUserIndex = [...messages].reverse().findIndex((m) => m.role === 'user');
    if (lastUserIndex === -1) return;
    const cutoffIndex = messages.length - 1 - lastUserIndex;
    const previousMessages = messages;

    // Keep up through the last user prompt while awaiting regenerated answer
    set({
      messages: messages.slice(0, cutoffIndex + 1),
      isSending: true,
      failedPrompt: null,
      error: null,
    });

    try {
      const res = await chatService.regenerateMessage(
        currentConversationId,
        selectedDocumentId || undefined
      );
      if (request !== view) return;
      const assistantMsg: Message = {
        id: Date.now() + 1,
        role: 'assistant',
        content: res.response,
        sources: res.sources,
        created_at: new Date().toISOString(),
      };

      set((state) => ({
        currentTitle: res.title || state.currentTitle,
        messages: [...state.messages, assistantMsg],
        isSending: false,
      }));

      get().fetchConversations();
    } catch (err: any) {
      if (request !== view) return;
      set({
        messages: previousMessages,
        error: err.response?.data?.detail || 'Failed to regenerate AI response',
        isSending: false,
      });
    }
  },

  renameConversation: async (conversationId: number, title: string) => {
    const request = session;
    try {
      const updated = await chatService.renameConversation(conversationId, title);
      if (request !== session) return;
      set((state) => ({
        conversations: state.conversations.map((c) => (c.id === conversationId ? updated : c)),
        currentTitle: state.currentConversationId === conversationId ? title : state.currentTitle,
      }));
    } catch (err: any) {
      if (request !== session) return;
      set({ error: err.response?.data?.detail || 'Failed to rename conversation' });
    }
  },

  deleteConversation: async (conversationId: number) => {
    const request = session;
    try {
      await chatService.deleteConversation(conversationId);
      if (request !== session) return;
      if (get().currentConversationId === conversationId) get().startNewChat();
      list++;
      set((state) => ({
        conversations: state.conversations.filter((c) => c.id !== conversationId),
        conversationCount: Math.max(0, state.conversationCount - 1),
        isLoadingConversations: false,
      }));
    } catch (err: any) {
      if (request !== session) return;
      set({ error: err.response?.data?.detail || 'Failed to delete conversation' });
    }
  },

  clearAllConversations: () => {
    session++;
    view++;
    list++;
    set({
      conversationCount: 0, hasOlder: false,
      conversations: [],
      isLoadingConversations: false,
      messages: [],
      isLoadingMessages: false,
      isSending: false,
      currentConversationId: null,
      currentTitle: null,
      failedPrompt: null,
      error: null,
    });
  },
}));
