import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useChatStore } from '../store/chatStore';
import { Pager } from '../components/common/Pager';
import { PAGE_SIZE } from '../services/pagination';
import type { Conversation } from '../types';
import { chatService } from '../services/chat';
import { downloadMarkdownFile, formatConversationMarkdown } from '../utils/export';
import {
  History as HistoryIcon,
  MessageSquare,
  Search,
  Trash2,
  Edit2,
  Clock,
  ArrowRight,
  MessageSquarePlus,
  AlertCircle,
  X,
  Download,
} from 'lucide-react';

export const History: React.FC = () => {
  const navigate = useNavigate();
  const {
    conversations,
    conversationCount,
    selectConversation,
    startNewChat,
    renameConversation,
    deleteConversation,
    deletionErrors,
    clearAllConversations,
  } = useChatStore();

  const [searchTerm, setSearchTerm] = useState('');
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [confirmClearAll, setConfirmClearAll] = useState(false);
  const [isClearingAll, setIsClearingAll] = useState(false);
  const [clearError, setClearError] = useState<string | null>(null);

  const [loadFailed, setLoadFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [filteredConversations, setRows] = useState<Conversation[]>([]);
  const [isLoadingConversations, setLoading] = useState(true);

  // Keep history search and paging independent of the sidebar's recent chats.
  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadFailed(false);
    chatService.getConversations(offset, searchTerm).then(({ items, total }) => {
      if (!active) return;
      if (!items.length && offset > 0) {
        setOffset(Math.max(0, offset - PAGE_SIZE));
        return;
      }
      setRows(items);
      setTotal(total);
    }).catch(() => {
      if (!active) return;
      setRows([]);
      setTotal(0);
      setLoadFailed(true);
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [conversations, offset, searchTerm, retry]);

  const handleSelect = (id: number) => {
    selectConversation(id);
    navigate('/chat');
  };

  const handleExportConversation = async (conv: Conversation) => {
    try {
      const fullMessages = await chatService.getFullConversation(conv.id);
      const title = conv.title || 'New Conversation';
      downloadMarkdownFile(title, formatConversationMarkdown(title, fullMessages));
    } catch {
      setClearError('Could not export this conversation.');
    }
  };

  const [renameError, setRenameError] = useState<string | null>(null);
  const [savingTitle, setSavingTitle] = useState(false);

  // Deletion, filtering and pagination can remove the editor without a cancel event.
  useEffect(() => {
    // A failed load cannot tell us whether the edited conversation was removed.
    if (isLoadingConversations || loadFailed) return;
    if (editingId === null || savingTitle || filteredConversations.some(row => row.id === editingId)) return;
    setEditingId(null);
    setEditTitle('');
    setRenameError(null);
  }, [editingId, filteredConversations, savingTitle, isLoadingConversations, loadFailed]);

  const handleSaveRename = async (id: number) => {
    if (savingTitle) return;
    if (!editTitle.trim()) {
      setRenameError('Enter a title.');
      return;
    }
    setSavingTitle(true);
    const error = await renameConversation(id, editTitle.trim());
    setSavingTitle(false);
    setRenameError(error ?? null);
    if (!error) setEditingId(null);
  };

  const handleClearAll = async () => {
    setIsClearingAll(true);
    setClearError(null);
    try {
      await chatService.clearAllConversations();
      clearAllConversations();
      setConfirmClearAll(false);
    } catch (err: any) {
      setClearError(err.response?.data?.detail || 'Failed to clear conversation history. Please try again.');
      setConfirmClearAll(false);
    } finally {
      setIsClearingAll(false);
    }
  };

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-white tracking-tight flex items-center gap-2">
            <HistoryIcon className="w-6 h-6 text-cyan-600 dark:text-cyan-400" />
            Conversation History
          </h1>
          <p className="text-slate-600 dark:text-slate-400 text-sm mt-0.5">
            Review past RAG interactions, export chats, or manage titles.
          </p>
        </div>

        <div className="flex items-center gap-3">
          {conversationCount > 0 && (
            <button
              onClick={() => setConfirmClearAll(true)}
              className="px-3.5 py-2.5 rounded-xl bg-red-500/10 hover:bg-red-500/20 text-red-600 dark:text-red-400 border border-red-500/20 font-medium text-xs flex items-center gap-1.5 transition-all"
            >
              <Trash2 className="w-4 h-4" />
              <span>Clear History</span>
            </button>
          )}

          <button
            onClick={() => {
              startNewChat();
              navigate('/chat');
            }}
            className="px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-medium text-xs flex items-center gap-2 shadow-lg shadow-indigo-600/25 transition-all glow-btn shrink-0"
          >
            <MessageSquarePlus className="w-4 h-4" />
            <span>New AI Conversation</span>
          </button>
        </div>
      </div>

      {/* Error Alert */}
      {clearError && (
        <div className="p-4 rounded-xl bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 text-xs flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{clearError}</span>
          </div>
          <button onClick={() => setClearError(null)} className="p-1 hover:text-slate-900 dark:hover:text-white" aria-label="Dismiss error">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Search Bar */}
      <div className="glass-panel p-4 rounded-2xl border border-slate-200 dark:border-white/10 flex items-center gap-3">
        <Search className="w-4 h-4 text-slate-400 shrink-0" />
        <input
          type="text"
          value={searchTerm}
          maxLength={200}
          onChange={(e) => { setOffset(0); setSearchTerm(e.target.value); }}
          placeholder="Search conversation history by title..."
          className="w-full bg-transparent text-slate-900 dark:text-white placeholder-slate-400 dark:placeholder-slate-500 text-sm focus:outline-none"
        />
      </div>

      {/* Conversation List Grid */}
      {isLoadingConversations ? (
        <div className="p-12 text-center text-slate-500 dark:text-slate-400 text-sm flex items-center justify-center gap-2">
          <span className="w-4 h-4 border-2 border-indigo-500 dark:border-indigo-400 border-t-transparent rounded-full animate-spin" />
          Loading chat history...
        </div>
      ) : loadFailed ? (
        <div role="alert" className="p-6 text-center text-red-600 dark:text-red-400">
          Could not load conversation history.
          <button className="ml-2 underline" onClick={() => setRetry(value => value + 1)}>Retry search</button>
        </div>
      ) : filteredConversations.length === 0 ? (
        <div className="glass-panel p-12 rounded-2xl border border-slate-200 dark:border-white/10 text-center text-slate-500 dark:text-slate-400 space-y-3">
          <MessageSquare className="w-10 h-10 mx-auto text-slate-400 dark:text-slate-600" />
          <p className="text-sm">No conversation history found.</p>
          <p className="text-xs text-slate-500">Start a chat to save answers grounded in your documents.</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredConversations.map((conv) => (
            <div
              key={conv.id}
              className="glass-panel p-5 rounded-2xl border border-slate-200 dark:border-white/10 hover:border-indigo-300 dark:hover:border-indigo-500/30 transition-all flex flex-col justify-between space-y-4 group relative"
            >
              <div>
                <div className="flex items-start justify-between gap-2 mb-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <div className="w-8 h-8 rounded-lg bg-cyan-100 dark:bg-cyan-500/20 text-cyan-600 dark:text-cyan-300 flex items-center justify-center shrink-0">
                      <MessageSquare className="w-4 h-4" />
                    </div>

                    {editingId === conv.id ? (
                      <div>
                        <input
                          aria-label="Conversation title"
                          value={editTitle}
                          readOnly={savingTitle}
                          onChange={(e) => setEditTitle(e.target.value)}
                          onBlur={() => { if (!renameError) handleSaveRename(conv.id); }}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') e.currentTarget.blur();
                            if (e.key === 'Enter' && renameError) handleSaveRename(conv.id);
                            if (e.key === 'Escape' && !savingTitle) setEditingId(null);
                          }}
                          autoFocus
                          className="bg-white dark:bg-slate-900 border border-indigo-500 rounded px-2 py-1 text-xs w-full"
                        />
                        {renameError && (
                          <div role="alert" className="text-xs text-red-600 dark:text-red-400">
                            {renameError}
                            <button disabled={savingTitle} className="ml-2 underline" onClick={() => handleSaveRename(conv.id)}>Retry rename</button>
                            <button disabled={savingTitle} className="ml-2 underline" onClick={() => setEditingId(null)}>Cancel</button>
                          </div>
                        )}
                      </div>
                    ) : (
                      <h3 className="font-bold text-slate-900 dark:text-white text-sm truncate">
                        {conv.title || 'New Conversation'}
                      </h3>
                    )}
                  </div>

                  <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                    <button
                      onClick={() => handleExportConversation(conv)}
                      title="Export Markdown (.md)"
                      className="p-1 text-slate-400 hover:text-slate-900 dark:hover:text-white"
                    >
                      <Download className="w-3.5 h-3.5" />
                    </button>
                    <button
                      onClick={() => {
                        setRenameError(null);
                        setEditingId(conv.id);
                        setEditTitle(conv.title || '');
                      }}
                      disabled={editingId !== null}
                      title="Rename"
                      className="p-1 text-slate-400 hover:text-slate-900 dark:hover:text-white"
                    >
                      <Edit2 className="w-3.5 h-3.5" />
                    </button>
                    <button
                      onClick={() => deleteConversation(conv.id)}
                      title="Delete"
                      className="p-1 text-slate-400 hover:text-red-500 dark:hover:text-red-400"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>

                {deletionErrors[conv.id] && (
                  <div role="alert" className="text-sm text-red-600 dark:text-red-400">
                    {deletionErrors[conv.id]}
                    <button className="ml-2 underline" onClick={() => deleteConversation(conv.id)}>
                      Retry deletion
                    </button>
                  </div>
                )}
                <p className="text-xs text-slate-600 dark:text-slate-400 line-clamp-2">
                  {conv.last_message_preview || 'No messages in this chat.'}
                </p>
              </div>

              <div className="flex items-center justify-between pt-3 border-t border-slate-200 dark:border-white/5 text-[11px] text-slate-500">
                <span className="flex items-center gap-1">
                  <Clock className="w-3 h-3" />
                  {new Date(conv.updated_at).toLocaleDateString()}
                </span>

                <button
                  onClick={() => handleSelect(conv.id)}
                  className="text-indigo-600 dark:text-indigo-400 hover:text-indigo-500 dark:hover:text-indigo-300 font-medium flex items-center gap-1"
                >
                  Resume <ArrowRight className="w-3 h-3" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <Pager offset={offset} total={total} loading={isLoadingConversations} move={setOffset} />

      {/* Clear All Confirmation Modal */}
      {confirmClearAll && (
        <div className="fixed inset-0 z-50 bg-black/50 dark:bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="glass-panel w-full max-w-md rounded-2xl p-6 border border-slate-200 dark:border-white/10 shadow-2xl space-y-4">
            <h3 className="text-lg font-bold text-slate-900 dark:text-white">Clear All Chat History</h3>
            <p className="text-xs text-slate-600 dark:text-slate-400">
              Are you sure you want to delete all saved conversations? This action cannot be undone.
            </p>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                onClick={() => setConfirmClearAll(false)}
                disabled={isClearingAll}
                className="px-4 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 text-xs font-medium hover:bg-slate-200 dark:hover:bg-slate-700 disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                onClick={handleClearAll}
                disabled={isClearingAll}
                className="px-4 py-2 rounded-xl bg-red-600 text-white text-xs font-medium hover:bg-red-500 disabled:opacity-50 flex items-center gap-2"
              >
                {isClearingAll ? (
                  <>
                    <span className="w-3 h-3 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    Clearing...
                  </>
                ) : (
                  'Clear All History'
                )}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
