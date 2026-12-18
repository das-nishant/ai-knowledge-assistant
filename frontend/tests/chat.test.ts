import { expect, it, vi } from 'vitest';
import { useChatStore } from '../src/store/chatStore';
import { chatService } from '../src/services/chat';

vi.mock('../src/services/chat', () => ({
  chatService: {
    getConversationDetail: vi.fn(),
    getConversations: vi.fn(() => Promise.resolve({ items: [], total: 0 })),
    sendMessage: vi.fn(),
    streamMessage: vi.fn(),
  },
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
  vi.mocked(chatService.streamMessage).mockReturnValueOnce(reply.promise);
  const pending = state().sendMessage('hello');
  state().startNewChat();
  reply.resolve({ conversation_id: 1, response: 'old', sources: [] });
  await pending;
  expect(state().messages).toEqual([]);
  expect(state().currentConversationId).toBeNull();
});

it('removes the optimistic message and retains a failed question for editing', async () => {
  state().startNewChat();
  vi.mocked(chatService.streamMessage).mockRejectedValueOnce({
    response: { data: { detail: [{ msg: 'validation failed' }] } },
  });
  await state().sendMessage('explain chapter 2');
  expect(state().messages).toEqual([]);
  expect(state().failedPrompt).toBe('explain chapter 2');
  expect(typeof state().error).toBe('string');
  expect(state().isSending).toBe(false);
  state().clearAllConversations();
  expect(state().failedPrompt).toBeNull();
});

it('does not restore a rejected prompt into another chat', async () => {
  const reply = Promise.withResolvers<never>();
  vi.mocked(chatService.streamMessage).mockReturnValueOnce(reply.promise);
  const pending = state().sendMessage('old question');
  state().startNewChat();
  reply.reject(new Error('offline'));
  await pending;
  expect(state().failedPrompt).toBeNull();
  expect(state().error).toBeNull();
});
