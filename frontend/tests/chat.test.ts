import { expect, it, vi } from 'vitest';
import { useChatStore } from '../src/store/chatStore';
import { chatService } from '../src/services/chat';

vi.mock('../src/services/chat', () => ({
  chatService: { getConversationDetail: vi.fn(), sendMessage: vi.fn() },
}));
const state = useChatStore.getState;

it('ignores a late conversation after switching', async () => {
  const first = Promise.withResolvers<any>();
  vi.mocked(chatService.getConversationDetail)
    .mockReturnValueOnce(first.promise)
    .mockResolvedValueOnce({ title: 'second', messages: [] } as any);
  const pending = state().selectConversation(1);
  await state().selectConversation(2);
  first.resolve({ title: 'first', messages: [] });
  await pending;
  expect(state().currentTitle).toBe('second');
});

it('does not restore messages after logout', async () => {
  const detail = Promise.withResolvers<any>();
  vi.mocked(chatService.getConversationDetail).mockReturnValueOnce(detail.promise);
  const pending = state().selectConversation(3);
  state().clearAllConversations();
  detail.resolve({ title: 'old', messages: [{ content: 'old' }] });
  await pending;
  expect(state().messages).toEqual([]);
  expect(state().isLoadingMessages).toBe(false);
});

it('does not append an old reply to a new chat', async () => {
  const reply = Promise.withResolvers<any>();
  vi.mocked(chatService.sendMessage).mockReturnValueOnce(reply.promise);
  const pending = state().sendMessage('hello');
  state().startNewChat();
  reply.resolve({ conversation_id: 1, response: 'old' });
  await pending;
  expect(state().messages).toEqual([]);
  expect(state().currentConversationId).toBeNull();
});
