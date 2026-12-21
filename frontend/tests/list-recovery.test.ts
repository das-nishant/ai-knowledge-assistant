import { expect, it, vi } from 'vitest';
import { useChatStore } from '../src/store/chatStore';
import { chatService } from '../src/services/chat';

it('clears the list failure after retry without disturbing the active chat error', async () => {
  const load = vi.spyOn(chatService, 'getConversations');
  try {
    for (const error of [null, 'Generation failed']) {
      useChatStore.setState({ error });
      load.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({ items: [], total: 0 });
      await useChatStore.getState().fetchConversations();
      expect(useChatStore.getState()).toMatchObject({ conversationsFailed: true, error });
      await useChatStore.getState().fetchConversations();
      expect(useChatStore.getState()).toMatchObject({ conversationsFailed: false, error });
    }
  } finally {
    load.mockRestore();
  }
});
