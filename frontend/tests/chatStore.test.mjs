import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { createServer } from 'vite';

const server = await createServer({
  configFile: false,
  server: { middlewareMode: true, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true },
});
after(() => server.close());
const { useChatStore } = await server.ssrLoadModule('/src/store/chatStore.ts');
const { chatService } = await server.ssrLoadModule('/src/services/chat.ts');
const { useDocumentStore } = await server.ssrLoadModule('/src/store/documentStore.ts');
const { documentService } = await server.ssrLoadModule('/src/services/documents.ts');
const state = useChatStore.getState;
const conversation = (id) => ({
  id, title: String(id), messages: [{ role: 'user', content: String(id) }],
});

test('slow detail response cannot overwrite the next conversation', async () => {
  const slow = Promise.withResolvers();
  chatService.getConversationDetail = async (id) => id === 1 ? slow.promise : conversation(id);
  const first = state().selectConversation(1);
  await state().selectConversation(2);
  slow.resolve(conversation(1));
  await first;
  assert.equal(state().currentTitle, '2');
  assert.deepEqual(state().messages, conversation(2).messages);
});

test('late answer and failed regeneration cannot overwrite a different view', async () => {
  chatService.getConversationDetail = async (id) => conversation(id);
  chatService.getConversations = async () => ({ items: [], total: 0 });
  const slow = Promise.withResolvers();
  chatService.streamMessage = () => slow.promise;
  state().startNewChat();
  const send = state().sendMessage('old question');
  await state().selectConversation(3);
  slow.resolve({ conversation_id: 4, response: 'old answer', sources: [] });
  await send;
  assert.equal(state().currentConversationId, 3);
  assert.deepEqual(state().messages, conversation(3).messages);
  const retry = Promise.withResolvers();
  chatService.streamRegenerateMessage = () => retry.promise;
  const regenerate = state().regenerateLastMessage();
  state().startNewChat();
  retry.reject(new Error('failed'));
  await regenerate;
  assert.deepEqual(state().messages, []);
  assert.equal(state().error, null);
  assert.equal(state().isSending, false);
});

test('polling resumes after reload and continues beyond the former retry limit', async (t) => {
  const docs = useDocumentStore.getState;
  let next;
  t.mock.method(globalThis, 'setTimeout', (callback) => { next = callback; });
  const pending = [{ id: 1, status: 'processing' }];
  documentService.getDocuments = async () => ({ items: pending, total: 1 });
  documentService.getStats = async () => ({});
  await docs().fetchDocuments();
  for (let attempt = 0; attempt < 26; attempt++) {
    const poll = next;
    next = undefined;
    await poll();
  }
  documentService.getDocuments = async () => ({ items: [{ id: 1, status: 'indexed' }], total: 1 });
  const poll = next;
  next = undefined;
  await poll();
  assert.equal(docs().documents[0].status, 'indexed');
  assert.equal(next, undefined);
  docs().reset();
});

test('loading older messages prepends the previous page and export fetches every page', async () => {
  const calls = [];
  chatService.getConversationDetail = async (id, offset = 0) => {
    calls.push(offset);
    return { id, title: 'Chat', total: 3, messages: (offset ? [1] : [2, 3]).map((id) => ({ id })) };
  };
  await state().selectConversation(5);
  assert.equal(state().hasOlder, true);
  await state().loadOlder();
  assert.deepEqual(state().messages.map((m) => m.id), [1, 2, 3]);
  assert.equal(state().hasOlder, false);
  const exported = await chatService.getFullConversation(5);
  assert.deepEqual(exported.map((m) => m.id), [1, 2, 3]);
  assert.deepEqual(calls, [0, 2, 0, 2]);
});

test('export refuses missing, overlapping and changing pages', async (t) => {
  for (const older of [
    { total: 3, messages: [] },
    { total: 3, messages: [{ id: 2 }] },
    { total: 4, messages: [{ id: 1 }] },
  ]) {
    const detail = t.mock.method(chatService, 'getConversationDetail', async (_, offset) =>
      offset ? older : { total: 3, messages: [{ id: 2 }, { id: 3 }] });
    await assert.rejects(chatService.getFullConversation(5), /changed during export/);
    detail.mock.restore();
  }
});

test('a rejected chat turn removes only the optimistic question', async () => {
  state().startNewChat();
  chatService.streamMessage = async () => { throw new Error('offline'); };
  await state().sendMessage('test');
  assert.deepEqual(state().messages, []);
  assert.equal(state().isSending, false);
  assert.ok(state().error);
});

test('late link creation and revocation cannot change a different chat', async () => {
  for (const enabled of [true, false]) {
    const pending = Promise.withResolvers();
    chatService.createShareLink = async () => pending.promise;
    chatService.revokeShareLink = async () => pending.promise;
    chatService.getConversationDetail = async id => ({ ...conversation(id), share_token: 'link-' + id });
    await state().selectConversation(10);
    const request = state().changeSharing(enabled);
    await state().selectConversation(11);
    pending.resolve({ share_token: 'late-link' });
    assert.equal(await request, false);
    assert.equal(state().currentShareToken, 'link-11');
  }
});

test('reopened chats regenerate with the last saved filter after a session reset', async () => {
  for (const scope of [{ scope_document_id: 7 }, { scope_folder: 'Notes' }]) {
    state().clearAllConversations();
    chatService.getConversationDetail = async () => ({ ...conversation(12), ...scope });
    let sent;
    chatService.streamRegenerateMessage = async (_, options) => {
      sent = options;
      return { response: 'Answer', sources: [] };
    };
    await state().selectConversation(12);
    await state().regenerateLastMessage();
    assert.equal(sent.documentId, scope.scope_document_id);
    assert.equal(sent.folder, scope.scope_folder);
  }
});

test('dashboard and sidebar share reads while new sessions and writes refresh', async () => {
  const original = chatService.getConversations;
  const pending = [];
  chatService.getConversations = () => {
    const next = Promise.withResolvers();
    pending.push(next);
    return next.promise;
  };
  try {
    state().clearAllConversations();
    const first = state().fetchConversations();
    assert.equal(state().fetchConversations(), first);
    assert.equal(pending.length, 1);
    const refreshed = state().fetchConversations(true);
    state().clearAllConversations();
    const current = state().fetchConversations();
    assert.equal(pending.length, 3);
    pending[2].resolve({ items: [], total: 0 });
    pending[1].resolve({ items: [conversation(2)], total: 1 });
    pending[0].resolve({ items: [conversation(1)], total: 1 });
    await Promise.all([first, refreshed, current]);
    assert.deepEqual(state().conversations, []);
  } finally {
    chatService.getConversations = original;
  }
});
