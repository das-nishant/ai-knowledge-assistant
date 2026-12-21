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

it('loads older pages until the global search match is present', async () => {
  const page = (id: number) => ({ title: 'Chat', total: 3, messages: [{ id }] }) as any;
  vi.mocked(chatService.getConversationDetail).mockResolvedValueOnce(page(3)).mockResolvedValueOnce(page(2));
  await state().selectConversation(8, 2);
  expect(state().searchMatch).toBe(2);
  expect(state().messages.map(m => m.id)).toEqual([2, 3]);
  expect(state().hasOlder).toBe(true);
  state().startNewChat();
  expect(state().searchMatch).toBeNull();
});

it('ignores pending search pages after navigation', async () => {
  const slow = Promise.withResolvers<any>();
  const detail = vi.mocked(chatService.getConversationDetail);
  detail.mockResolvedValueOnce({ total: 2, messages: [{ id: 2 }] } as any).mockReturnValueOnce(slow.promise);
  const pending = state().selectConversation(8, 1);
  await Promise.resolve();
  state().startNewChat();
  slow.resolve({ messages: [{ id: 1 }] });
  await pending;
  expect(state().messages).toEqual([]);
  expect(state().searchMatch).toBeNull();
});

it('isolates drafts and scope and forgets both on session reset', async () => {
  vi.mocked(chatService.getConversationDetail).mockResolvedValue({ messages: [] } as any);
  state().clearAllConversations();
  await state().selectConversation(1);
  state().setInputPrompt('first draft');
  state().setSelectedDocumentId(4);
  await state().selectConversation(2);
  expect(state()).toMatchObject({ inputPrompt: '', selectedDocumentId: null });
  state().setSelectedFolder('Notes');
  state().setInputPrompt('second draft');
  await state().selectConversation(1);
  expect(state()).toMatchObject({ inputPrompt: 'first draft', selectedDocumentId: 4, selectedFolder: null });
  state().startNewChat();
  expect(state()).toMatchObject({ inputPrompt: '', selectedDocumentId: null, selectedFolder: null });
  await state().selectConversation(2);
  expect(state()).toMatchObject({ inputPrompt: 'second draft', selectedFolder: 'Notes' });
  state().clearAllConversations();
  await state().selectConversation(1);
  expect(state()).toMatchObject({ inputPrompt: '', selectedDocumentId: null, selectedFolder: null });
});

it('remembers an explicit all-documents selection even without a draft', async () => {
  for (const saved of [{ scope_document_id: 4 }, { scope_folder: 'Notes' }]) {
    state().clearAllConversations();
    vi.mocked(chatService.getConversationDetail).mockResolvedValue({ messages: [], ...saved } as any);
    await state().selectConversation(1);
    state().setSelectedFolder(null);
    state().setSelectedDocumentId(null);
    await state().selectConversation(2);
    await state().selectConversation(1);
    expect(state()).toMatchObject({ selectedDocumentId: null, selectedFolder: null, inputPrompt: '' });
    state().clearAllConversations();
    await state().selectConversation(1);
    expect(state().selectedDocumentId ?? state().selectedFolder).toBe(saved.scope_document_id ?? saved.scope_folder);
  }
});
