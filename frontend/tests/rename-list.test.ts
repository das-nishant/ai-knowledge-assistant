import { expect, it, vi } from 'vitest';
import { useChatStore } from '../src/store/chatStore';
import { chatService } from '../src/services/chat';

it('keeps a completed rename but accepts other rows and future refreshes', async () => {
  const state = useChatStore.getState;
  const pending = Promise.withResolvers<any>();
  const old = { id: 1, title: 'Old' };
  const updated = { ...old, title: 'Updated' };
  vi.spyOn(chatService, 'getConversations').mockReturnValueOnce(pending.promise)
    .mockResolvedValueOnce({ items: [{ ...old, title: 'Later' }], total: 1 } as any);
  vi.spyOn(chatService, 'renameConversation').mockResolvedValue(updated as any);
  useChatStore.setState({ conversations: [old] as any, currentConversationId: 1 });
  const loading = state().fetchConversations();
  await state().renameConversation(1, updated.title);
  pending.resolve({ items: [old, { id: 2 }], total: 2 });
  await loading;
  expect(state()).toMatchObject({
    conversations: [updated, { id: 2 }], currentTitle: 'Updated', isLoadingConversations: false,
  });
  await state().fetchConversations();
  expect(state().conversations[0].title).toBe('Later');
});
