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

it('keeps the confirmed title when an older detail request delivers messages', async () => {
  const state = useChatStore.getState;
  state().clearAllConversations();
  const pending = Promise.withResolvers<any>();
  const detail = vi.spyOn(chatService, 'getConversationDetail').mockReturnValueOnce(pending.promise);
  vi.spyOn(chatService, 'renameConversation').mockResolvedValue({ id: 7, title: 'Confirmed' } as any);
  const loading = state().selectConversation(7);
  await state().renameConversation(7, 'Confirmed');
  pending.resolve({ title: 'Old', messages: [{ id: 1 }], total: 1 });
  await loading;
  expect(state()).toMatchObject({ currentTitle: 'Confirmed', messages: [{ id: 1 }], isLoadingMessages: false });
  detail.mockResolvedValueOnce({ title: 'Fresh', messages: [], total: 0 } as any);
  await state().selectConversation(7);
  expect(state().currentTitle).toBe('Fresh');
});
