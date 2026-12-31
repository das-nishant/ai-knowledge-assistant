import { create } from 'zustand';
import { Conversation, Message } from '../types';
import { chatService } from '../services/chat';

interface Composer {
  scopeEdited: boolean;
  inputPrompt: string;
  selectedDocumentId: number | null;
  selectedFolder: string | null;
}

const blankComposer: Composer = { scopeEdited: false, inputPrompt: '', selectedDocumentId: null, selectedFolder: null };
const composers = new Map<number, Composer>();

function rememberComposer({ currentConversationId, inputPrompt, selectedDocumentId, selectedFolder, scopeEdited }: ChatState) {
  if (currentConversationId === null) return;
  if (scopeEdited || inputPrompt || selectedDocumentId !== null || selectedFolder !== null) {
    composers.set(currentConversationId, { inputPrompt, selectedDocumentId, selectedFolder, scopeEdited });
  } else {
    composers.delete(currentConversationId);
  }
}

interface ChatState extends Composer {
  conversations: Conversation[];
  conversationCount: number;
  hasOlder: boolean;
  loadOlder: () => Promise<void>;
  currentConversationId: number | null;
  currentTitle: string | null;
  currentShareToken: string | null;
  messages: Message[];
  setInputPrompt: (value: string) => void;
  conversationsFailed: boolean;
  isLoadingConversations: boolean;
  isLoadingMessages: boolean;
  isSending: boolean;
  error: string | null;
  failedPrompt: string | null;
  deletionErrors: Record<number, string>;

  changeSharing: (enabled: boolean) => Promise<boolean>;
  clearError: () => void;
  setSelectedDocumentId: (docId: number | null) => void;
  setSelectedFolder: (folder: string | null) => void;
  fetchConversations: (refresh?: boolean) => Promise<void>;
  searchMatch: number | null;
  selectConversation: (conversationId: number, messageId?: number) => Promise<void>;
  startNewChat: () => void;
  sendMessage: (prompt: string) => Promise<boolean | undefined>;
  regenerateLastMessage: () => Promise<void>;
  renameConversation: (conversationId: number, title: string) => Promise<string | undefined>;
  deleteConversation: (conversationId: number) => Promise<void>;
  clearAllConversations: () => void;
}

// Invalidate pending results even when the same conversation is reopened.
let view = 0;
let list = 0;
let pendingList: { revision: number; promise: Promise<void> } | undefined;
// Only the newest list request can commit. Overlay renames completed during that request.
let pendingTitles: Map<number, string> | undefined;
let session = 0;

export const useChatStore = create<ChatState>((set, get) => ({
  searchMatch: null,
  conversations: [],
  conversationCount: 0,
  hasOlder: false,
  currentConversationId: null,
  currentTitle: null,
  currentShareToken: null,
  messages: [],
  ...blankComposer,
  setInputPrompt: (inputPrompt) => set({ inputPrompt }),
  conversationsFailed: false,
  isLoadingConversations: false,
  isLoadingMessages: false,
  isSending: false,
  failedPrompt: null,
  error: null,

  deletionErrors: {},
  clearError: () => set({ failedPrompt: null, error: null }),

  setSelectedDocumentId: (docId: number | null) =>
    set({ scopeEdited: true, selectedDocumentId: docId, ...(docId !== null ? { selectedFolder: null } : {}) }),

  setSelectedFolder: (folder: string | null) =>
    set({ scopeEdited: true, selectedFolder: folder, ...(folder !== null ? { selectedDocumentId: null } : {}) }),

  fetchConversations: (refresh = false) => {
    if (!refresh && pendingList?.revision === list) return pendingList.promise;
    const request = ++list;
    const load = async () => {
      const titles = new Map<number, string>();
      pendingTitles = titles;
      set({ isLoadingConversations: true, conversationsFailed: false });
      try {
        const convs = await chatService.getConversations();
        if (request !== list) return;
        const conversations = convs.items.map(row =>
          titles.has(row.id) ? { ...row, title: titles.get(row.id)! } : row
        );
        set({ conversations, conversationCount: convs.total, isLoadingConversations: false });
      } catch {
        if (request !== list) return;
        set({
          conversationsFailed: true,
          isLoadingConversations: false,
        });
      } finally {
        if (pendingTitles === titles) pendingTitles = undefined;
        if (pendingList?.revision === request) pendingList = undefined;
      }
    };
    const promise = load();
    pendingList = { revision: request, promise };
    return promise;
  },

  selectConversation: async (conversationId: number, messageId?: number) => {
    const request = ++view;
    rememberComposer(get());
    set({
      ...(composers.get(conversationId) ?? blankComposer),
      searchMatch: null,
      currentConversationId: conversationId,
      hasOlder: false,
      messages: [],
      currentTitle: null,
      currentShareToken: null,
      isSending: false,
      isLoadingMessages: true,
      failedPrompt: null,
      error: null,
    });
    try {
      const detail = await chatService.getConversationDetail(conversationId);
      if (request !== view) return;
      const messages = [...detail.messages];
      const seen = new Set(messages.map(message => message.id));
      while (messageId !== undefined && !seen.has(messageId) && messages.length < detail.total) {
        const page = await chatService.getConversationDetail(conversationId, messages.length);
        if (request !== view) return;
        const earlier = page.messages.filter(message => !seen.has(message.id));
        if (!earlier.length) break;
        earlier.forEach(message => seen.add(message.id));
        messages.unshift(...earlier);
      }
      const missing = messageId !== undefined && !seen.has(messageId);
      set({
        searchMatch: missing ? null : messageId ?? null,
        error: missing ? 'This message is no longer available.' : null,
        // Selection clears the title. A non-null value was confirmed during this load.
        currentTitle: get().currentTitle ?? detail.title,
        ...(get().scopeEdited || composers.has(conversationId) ? {} : {
          selectedDocumentId: detail.scope_document_id ?? null,
          selectedFolder: detail.scope_folder ?? null,
        }),
        currentShareToken: detail.share_token ?? null,
        messages,
        hasOlder: detail.total > messages.length,
        isLoadingMessages: false,
      });
    } catch (err: any) {
      if (request !== view) return;
      set({
        ...blankComposer,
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
    rememberComposer(get());
    view++;
    set({
      ...blankComposer,
      isLoadingMessages: false,
      isSending: false,
      searchMatch: null,
      currentConversationId: null,
      hasOlder: false,
      currentTitle: 'New Conversation',
      currentShareToken: null,
      messages: [],
      failedPrompt: null,
      error: null,
    });
  },

  sendMessage: async (prompt: string) => {
    const request = view;
    const { currentConversationId, selectedDocumentId, selectedFolder, messages } = get();

    if (get().isSending || get().isLoadingMessages) return;
    const tempUserMsg: Message = {
      id: Date.now(),
      role: 'user',
      content: prompt,
      created_at: new Date().toISOString(),
    };

    set({
      messages: [...messages, tempUserMsg],
      searchMatch: null,
      isSending: true,
      failedPrompt: null,
      error: null,
    });

    const tempAssistantId = Date.now() + 1;

    try {
      const res = await chatService.streamMessage(prompt, {
        conversationId: currentConversationId || undefined,
        documentId: selectedDocumentId || undefined,
        folder: selectedFolder || undefined,
        onToken: (token: string) => {
          if (request !== view) return;
          set((state) => {
            const existingIndex = state.messages.findIndex((m) => m.id === tempAssistantId);
            if (existingIndex === -1) {
              const streamingMsg: Message = {
                id: tempAssistantId,
                role: 'assistant',
                content: token,
                sources: [],
                created_at: new Date().toISOString(),
              };
              return { messages: [...state.messages, streamingMsg] };
            }
            return {
              messages: state.messages.map((m) =>
                m.id === tempAssistantId ? { ...m, content: m.content + token } : m
              ),
            };
          });
        },
      });
      if (request !== view) return;

      set((state) => {
        const hasStreamingMsg = state.messages.some((m) => m.id === tempAssistantId);
        const finalizedMessages = hasStreamingMsg
          ? state.messages.map((m) =>
              m.id === tempAssistantId
                ? { ...m, content: res.response, sources: res.sources }
                : m
            )
          : [
              ...state.messages,
              {
                id: tempAssistantId,
                role: 'assistant' as const,
                content: res.response,
                sources: res.sources,
                created_at: new Date().toISOString(),
              },
            ];

        return {
          currentConversationId: res.conversation_id,
          currentTitle: res.title || state.currentTitle,
          messages: finalizedMessages,
          isSending: false,
        };
      });

      void get().fetchConversations(true);
      return true;
    } catch (err: any) {
      if (request !== view) return;
      const detail = err.response?.data?.detail || err.message;
      set({
        messages,
        failedPrompt: prompt,
        error: typeof detail === 'string' && detail ? detail : 'Failed to generate AI response',
        isSending: false,
      });
      return false;
    }
  },

  regenerateLastMessage: async () => {
    const request = view;
    const { currentConversationId, selectedDocumentId, selectedFolder, messages, isSending } = get();
    if (!currentConversationId || isSending || get().isLoadingMessages) return;

    const lastUserIndex = [...messages].reverse().findIndex((m) => m.role === 'user');
    if (lastUserIndex === -1) return;
    const cutoffIndex = messages.length - 1 - lastUserIndex;
    const previousMessages = messages;

    // Keep up through the last user prompt while awaiting regenerated answer
    set({
      messages: messages.slice(0, cutoffIndex + 1),
      searchMatch: null,
      isSending: true,
      failedPrompt: null,
      error: null,
    });

    const tempAssistantId = Date.now() + 1;

    try {
      const res = await chatService.streamRegenerateMessage(currentConversationId, {
        documentId: selectedDocumentId || undefined,
        folder: selectedFolder || undefined,
        onToken: (token: string) => {
          if (request !== view) return;
          set((state) => {
            const existingIndex = state.messages.findIndex((m) => m.id === tempAssistantId);
            if (existingIndex === -1) {
              const streamingMsg: Message = {
                id: tempAssistantId,
                role: 'assistant',
                content: token,
                sources: [],
                created_at: new Date().toISOString(),
              };
              return { messages: [...state.messages, streamingMsg] };
            }
            return {
              messages: state.messages.map((m) =>
                m.id === tempAssistantId ? { ...m, content: m.content + token } : m
              ),
            };
          });
        },
      });
      if (request !== view) return;

      set((state) => {
        const hasStreamingMsg = state.messages.some((m) => m.id === tempAssistantId);
        const finalizedMessages = hasStreamingMsg
          ? state.messages.map((m) =>
              m.id === tempAssistantId
                ? { ...m, content: res.response, sources: res.sources }
                : m
            )
          : [
              ...state.messages,
              {
                id: tempAssistantId,
                role: 'assistant' as const,
                content: res.response,
                sources: res.sources,
                created_at: new Date().toISOString(),
              },
            ];

        return {
          currentTitle: res.title || state.currentTitle,
          messages: finalizedMessages,
          isSending: false,
        };
      });

      get().fetchConversations(true);
    } catch (err: any) {
      if (request !== view) return;
      const detail = err.response?.data?.detail || err.message;
      set({
        messages: previousMessages,
        error: typeof detail === 'string' && detail ? detail : 'Failed to regenerate AI response',
        isSending: false,
      });
    }
  },

  changeSharing: async (enabled: boolean) => {
    const request = view;
    const { currentConversationId: id, isLoadingMessages } = get();
    if (!id || isLoadingMessages) return false;
    try {
      let token: string | null = null;
      if (enabled) {
        token = (await chatService.createShareLink(id)).share_token;
      } else {
        await chatService.revokeShareLink(id);
      }
      if (request !== view || get().currentConversationId !== id) return false;
      set({ currentShareToken: token });
      return true;
    } catch {
      if (request === view) {
        set({ error: enabled ? 'Could not create share link.' : 'Could not revoke share link.' });
      }
      return false;
    }
  },

  renameConversation: async (conversationId: number, title: string) => {
    const request = session;
    try {
      const updated = await chatService.renameConversation(conversationId, title);
      if (request !== session) return;
      pendingTitles?.set(conversationId, updated.title ?? title);
      set((state) => ({
        conversations: state.conversations.map((c) => (c.id === conversationId ? updated : c)),
        currentTitle: state.currentConversationId === conversationId ? (updated.title ?? title) : state.currentTitle,
      }));
    } catch (err: any) {
      if (request !== session) return;
      const detail = err.response?.data?.detail;
      const error = typeof detail === 'string' && detail ? detail : 'Failed to rename conversation';
      set({ error });
      return error;
    }
  },

  deleteConversation: async (conversationId: number) => {
    const request = session;
    try {
      set((state) => {
        const deletionErrors = { ...state.deletionErrors };
        delete deletionErrors[conversationId];
        return { deletionErrors };
      });
      await chatService.deleteConversation(conversationId);
      if (request !== session) return;
      if (get().currentConversationId === conversationId) get().startNewChat();
      composers.delete(conversationId);
      list++;
      set((state) => ({
        conversations: state.conversations.filter((c) => c.id !== conversationId),
        conversationCount: Math.max(0, state.conversationCount - 1),
        isLoadingConversations: false,
      }));
    } catch (err: any) {
      if (request !== session) return;
      const detail = err.response?.data?.detail;
      const error = typeof detail === 'string' && detail ? detail : 'Failed to delete conversation';
      set((state) => ({ deletionErrors: { ...state.deletionErrors, [conversationId]: error } }));
    }
  },

  clearAllConversations: () => {
    composers.clear();
    session++;
    pendingTitles = undefined;
    pendingList = undefined;
    view++;
    list++;
    set({
      ...blankComposer,
      deletionErrors: {},
      conversationCount: 0, hasOlder: false,
      conversations: [],
      conversationsFailed: false,
      isLoadingConversations: false,
      messages: [],
      isLoadingMessages: false,
      isSending: false,
      searchMatch: null,
      currentConversationId: null,
      currentTitle: null,
      currentShareToken: null,
      failedPrompt: null,
      error: null,
    });
  },
}));
