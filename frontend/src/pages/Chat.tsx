import { chatService } from '../services/chat';
import React, { useState, useEffect, useRef } from 'react';
import 'highlight.js/styles/atom-one-dark.css';

import { MarkdownRenderer } from '../components/common/MarkdownRenderer';
import { useChatStore } from '../store/chatStore';
import { useDocumentStore } from '../store/documentStore';
import type { CitationSource } from '../types';
import {
  downloadMarkdownFile,
  exportMarkdownAsPdf,
  formatConversationMarkdown,
} from '../utils/export';
import {
  Send,
  Bot,
  User as UserIcon,
  FileText,
  BookOpen,
  Copy,
  Check,
  Sparkles,
  Edit2,
  Plus,
  Download,
  Layers,
  X,
  RotateCcw,
  AlertCircle,
  ListChecks,
  HelpCircle,
  Lightbulb,
  Share2,
} from 'lucide-react';

const QUICK_MODES = [
  {
    id: 'summarize',
    label: 'Summarize',
    icon: Sparkles,
    prompt:
      'Provide a clear, structured summary of the key topics, main findings, and conclusions from the selected document(s).',
  },
  {
    id: 'quiz',
    label: 'Quiz Me',
    icon: HelpCircle,
    prompt:
      'Create a 5-question multiple-choice quiz based on the selected document(s) to test my understanding, with the answer key at the bottom.',
  },
  {
    id: 'actions',
    label: 'Action Items',
    icon: ListChecks,
    prompt:
      'Extract all action items, tasks, deadlines, and key dates mentioned in the selected document(s) as a structured checklist.',
  },
  {
    id: 'explain',
    label: 'Explain Simply',
    icon: Lightbulb,
    prompt:
      'Explain the core concepts in the selected document(s) in simple, beginner-friendly language with clear examples.',
  },
] as const;

function cleanCitationText(text: string): string {
  return text.replace(/^Page\s+\d+\s+of\s+[^:\n]+:\s*/i, '').trim();
}

function deduplicateSources(sources: CitationSource[]): CitationSource[] {
  const byKey = new Map<string, CitationSource>();
  for (const src of sources) {
    const cleanContent = cleanCitationText(src.content);
    const key = `${src.document_id ?? ''}:${src.filename}:${src.page ?? ''}`;
    const existing = byKey.get(key);
    if (!existing) {
      byKey.set(key, { ...src, content: cleanContent });
    } else if (cleanContent && !existing.content.includes(cleanContent)) {
      existing.content = `${existing.content}\n\n${cleanContent}`;
    }
  }
  return Array.from(byKey.values());
}

export const Chat: React.FC = () => {
  const {
    messages,
    searchMatch,
    loadOlder,
    hasOlder,
    currentTitle,
    currentConversationId,
    currentShareToken,
    changeSharing,
    selectedDocumentId,
    selectedFolder,
    isSending,
    isLoadingMessages,
    failedPrompt,
    error,
    clearError,
    setSelectedDocumentId,
    setSelectedFolder,
    sendMessage,
    regenerateLastMessage,
    startNewChat,
    renameConversation,
  } = useChatStore();

  const { documents, hasLoaded: hasLoadedDocuments, isLoading: loadingDocuments, fetchDocuments } = useDocumentStore();

  const [inputPrompt, setInputPrompt] = useState('');
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const [activeCitation, setActiveCitation] = useState<CitationSource | null>(null);
  const [isRenaming, setIsRenaming] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [copiedCitation, setCopiedCitation] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const [shareCopied, setShareCopied] = useState(false);
  const [isSharing, setIsSharing] = useState(false);

  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetchDocuments(undefined, 0, true);
  }, [fetchDocuments]);

  // Keep the chosen scope even when the library refreshes or a file is deleted.
  const scoped = selectedDocumentId !== null || selectedFolder !== null;
  const scopeBlocked = scoped && (!hasLoadedDocuments || !documents.some((doc) =>
    doc.status === 'indexed' && (selectedDocumentId !== null
      ? doc.id === selectedDocumentId
      : doc.folder === selectedFolder)
  ));
  const cannotSend = isSending || isLoadingMessages || scopeBlocked;

  const latestMessageId = messages.at(-1)?.id;
  const latestMessageLength = messages.at(-1)?.content.length ?? 0;
  useEffect(() => {
    if (searchMatch !== null) {
      document.getElementById(`message-${searchMatch}`)?.scrollIntoView({ block: 'center' });
      return;
    }
    messagesEndRef.current?.scrollIntoView({ behavior: isSending ? 'auto' : 'smooth' });
  }, [latestMessageId, latestMessageLength, isSending, searchMatch]);

  useEffect(() => {
    setActiveCitation(null);
    setIsRenaming(false);
    setShareOpen(false);
    setShareCopied(false);
  }, [currentConversationId]);

  const handleSend = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!inputPrompt.trim() || cannotSend) return;

    const prompt = inputPrompt;
    setInputPrompt('');
    const sent = await sendMessage(prompt);
    if (sent === false) setInputPrompt((draft) => draft || prompt);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const copyToClipboard = (text: string, msgId: number) => {
    navigator.clipboard.writeText(text);
    setCopiedId(msgId);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const handleSaveTitle = () => {
    if (currentConversationId && newTitle.trim()) {
      renameConversation(currentConversationId, newTitle.trim());
      setIsRenaming(false);
    }
  };

  const handleShareToggle = async () => {
    if (!currentConversationId || isSharing) return;
    if (currentShareToken) {
      setShareOpen((prev) => !prev);
      return;
    }
    setIsSharing(true);
    try {
      if (await changeSharing(true)) setShareOpen(true);
    } finally {
      setIsSharing(false);
    }
  };

  const handleCopyShareUrl = () => {
    if (!currentShareToken) return;
    const url = `${window.location.origin}/share/${currentShareToken}`;
    navigator.clipboard.writeText(url);
    setShareCopied(true);
    setTimeout(() => setShareCopied(false), 2000);
  };

  const handleRevokeShare = async () => {
    if (!currentConversationId || isSharing) return;
    setIsSharing(true);
    try {
      if (await changeSharing(false)) setShareOpen(false);
    } finally {
      setIsSharing(false);
    }
  };

  const handleExportChat = async (format: 'md' | 'pdf') => {
    if (messages.length === 0) return;
    let exported = messages;
    if (hasOlder && currentConversationId) {
      try {
        exported = await chatService.getFullConversation(currentConversationId);
      } catch {
        useChatStore.setState({ error: 'Could not download the complete conversation.' });
        return;
      }
    }
    const title = currentTitle || 'Conversation';
    const mdContent = formatConversationMarkdown(title, exported);
    if (format === 'md') {
      downloadMarkdownFile(title || 'chat_export', mdContent);
    } else {
      const opened = exportMarkdownAsPdf(title, mdContent);
      if (!opened) {
        useChatStore.setState({ error: 'Please allow pop-ups to export as PDF.' });
      }
    }
  };

  const handleRegenerateLast = () => {
    if (messages.length >= 2 && !cannotSend) {
      regenerateLastMessage();
    }
  };

  const availableFolders = Array.from(
    new Set(documents.map((d) => d.folder).filter((f): f is string => Boolean(f)))
  ).sort();

  const scopeValue = selectedFolder
    ? `folder:${selectedFolder}`
    : selectedDocumentId
      ? `doc:${selectedDocumentId}`
      : '';

  return (
    <div className="h-[calc(100vh-6.5rem)] flex flex-col glass-panel rounded-2xl border border-slate-200 dark:border-white/10 overflow-hidden relative">
      {/* Header Bar */}
      <div className="px-6 py-3.5 border-b border-slate-200 dark:border-white/10 bg-white/85 dark:bg-slate-900/80 flex items-center justify-between gap-4 shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-8 h-8 rounded-xl bg-indigo-100 dark:bg-indigo-600/30 border border-indigo-200 dark:border-indigo-400/30 flex items-center justify-center text-indigo-600 dark:text-indigo-400 shrink-0">
            <Sparkles className="w-4 h-4" />
          </div>

          {isRenaming ? (
            <div className="flex items-center gap-2">
              <input
                type="text"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                className="bg-white dark:bg-slate-800 border border-indigo-400 dark:border-indigo-500/50 text-slate-900 dark:text-white text-xs px-2 py-1 rounded focus:outline-none"
              />
              <button
                onClick={handleSaveTitle}
                className="text-xs bg-indigo-600 px-2 py-1 rounded text-white font-medium"
              >
                Save
              </button>
              <button
                onClick={() => setIsRenaming(false)}
                className="text-xs text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
              >
                Cancel
              </button>
            </div>
          ) : (
            <div className="flex items-center gap-2 truncate">
              <h2 className="font-bold text-slate-900 dark:text-white text-sm truncate">
                {currentTitle || 'New Conversation'}
              </h2>
              {currentConversationId && (
                <button
                  onClick={() => {
                    setNewTitle(currentTitle || '');
                    setIsRenaming(true);
                  }}
                  className="text-slate-400 dark:text-slate-500 hover:text-slate-700 dark:hover:text-slate-300 p-1"
                  title="Rename Title"
                >
                  <Edit2 className="w-3 h-3" />
                </button>
              )}
            </div>
          )}
        </div>

        <div className="flex items-center gap-3">
          {/* Document Scope Filter Dropdown */}
          <div className="relative flex items-center gap-1.5 bg-slate-100 dark:bg-slate-800/80 border border-slate-200 dark:border-white/10 px-3 py-1.5 rounded-xl text-xs text-slate-600 dark:text-slate-300">
            <Layers className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
            <span className="hidden sm:inline text-slate-500 dark:text-slate-400">Context:</span>
            <select
              aria-label="Chat context"
              value={scopeBlocked ? 'unavailable' : scopeValue}
              onChange={(e) => {
                const val = e.target.value;
                if (!val) {
                  setSelectedFolder(null);
                  setSelectedDocumentId(null);
                } else if (val.startsWith('folder:')) {
                  setSelectedFolder(val.slice(7));
                } else if (val.startsWith('doc:')) {
                  setSelectedDocumentId(Number(val.slice(4)));
                }
              }}
              className="bg-transparent text-slate-900 dark:text-white font-medium text-xs focus:outline-none cursor-pointer pr-1"
            >
              {scopeBlocked && (
                <option value="unavailable" disabled>
                  {loadingDocuments ? 'Checking selection…' : 'Selection unavailable'}
                </option>
              )}
              <option value="" className="bg-white dark:bg-slate-900 text-slate-900 dark:text-white">
                All Knowledge Base Documents
              </option>
              {availableFolders.length > 0 && (
                <optgroup label="Folders" className="bg-white dark:bg-slate-900 text-slate-900 dark:text-white">
                  {availableFolders.map((folderName) => (
                    <option key={`folder:${folderName}`} value={`folder:${folderName}`}>
                      📁 {folderName}
                    </option>
                  ))}
                </optgroup>
              )}
              <optgroup label="Documents" className="bg-white dark:bg-slate-900 text-slate-900 dark:text-white">
                {documents.filter((doc) => doc.status !== 'deleting').map((doc) => (
                  <option disabled={doc.status !== 'indexed'} key={doc.id} value={`doc:${doc.id}`}>
                    📄 {doc.filename} (#{doc.id})
                  </option>
                ))}
              </optgroup>
            </select>
          </div>

          {messages.length > 0 && (
            <div className="flex items-center gap-1">
              {currentConversationId && (
                <button
                  onClick={() => void handleShareToggle()}
                  disabled={isSharing}
                  className={`p-2 rounded-xl transition-colors flex items-center gap-1 text-xs ${
                    currentShareToken
                      ? 'text-indigo-600 dark:text-indigo-400 bg-indigo-50 dark:bg-indigo-500/15'
                      : 'text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-white/5'
                  }`}
                  title="Share a snapshot of this conversation"
                >
                  <Share2 className="w-4 h-4" />
                  <span className="hidden md:inline">Share</span>
                </button>
              )}
              <button
                onClick={() => handleExportChat('md')}
                className="p-2 text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-white/5 rounded-xl transition-colors flex items-center gap-1 text-xs"
                title="Export Conversation to Markdown (.md)"
              >
                <Download className="w-4 h-4" />
                <span className="hidden md:inline">.md</span>
              </button>
              <button
                onClick={() => handleExportChat('pdf')}
                className="p-2 text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-white/5 rounded-xl transition-colors flex items-center gap-1 text-xs"
                title="Export Conversation to PDF"
              >
                <FileText className="w-4 h-4" />
                <span className="hidden md:inline">.pdf</span>
              </button>
            </div>
          )}

          <button
            onClick={startNewChat}
            className="p-2 text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-white/5 rounded-xl transition-colors"
            title="Start New Chat"
          >
            <Plus className="w-4 h-4" />
          </button>
        </div>
      </div>

      {shareOpen && currentShareToken && (
        <div className="px-4 py-2.5 bg-indigo-50/90 dark:bg-indigo-500/10 border-b border-indigo-200 dark:border-indigo-500/20 flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex items-center gap-2 min-w-0">
            <Share2 className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400 shrink-0" />
            <span className="text-slate-700 dark:text-slate-200 font-medium">Snapshot · Revoke and share again to include changes</span>
            <code className="px-2 py-0.5 rounded bg-white dark:bg-slate-900 border border-slate-200 dark:border-white/10 text-[11px] truncate max-w-xs md:max-w-md">
              {`${window.location.origin}/share/${currentShareToken}`}
            </code>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleCopyShareUrl}
              className="px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-medium"
            >
              {shareCopied ? 'Copied!' : 'Copy Link'}
            </button>
            <button
              type="button"
              disabled={isSharing}
              onClick={() => void handleRevokeShare()}
              className="px-2.5 py-1 rounded-lg bg-red-500/10 hover:bg-red-500/20 text-red-600 dark:text-red-400 font-medium"
            >
              Revoke
            </button>
          </div>
        </div>
      )}

      {/* Messages Scrollable Container */}
      <div className="flex-1 overflow-y-auto p-4 md:p-6 space-y-6">
        {hasOlder && (
          <button onClick={loadOlder} disabled={isLoadingMessages || isSending}
            className="block mx-auto text-sm text-cyan-700 dark:text-cyan-300 disabled:opacity-50">
            {isLoadingMessages ? 'Loading...' : 'Load earlier messages'}
          </button>
        )}
        {messages.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center max-w-md mx-auto p-6 space-y-4">
            <div className="w-16 h-16 rounded-2xl bg-indigo-50 dark:bg-indigo-600/20 border border-indigo-200 dark:border-indigo-400/30 flex items-center justify-center text-indigo-600 dark:text-indigo-400 shadow-xl shadow-indigo-500/15">
              <Bot className="w-8 h-8" />
            </div>
            <div>
              <h3 className="text-lg font-bold text-slate-900 dark:text-white">Grounded AI Knowledge Assistant</h3>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                Ask any question based on your uploaded PDFs. Responses are retrieved directly from ChromaDB vector search with exact source page citations.
              </p>
            </div>

            <div className="grid grid-cols-1 gap-2 w-full pt-4">
              {[
                'Summarize the core topics in my uploaded documents.',
                'What are the key takeaways from page 1?',
                'Explain concepts mentioned in the PDF.',
              ].map((suggestion, idx) => (
                <button
                  key={idx}
                  onClick={() => {
                    setInputPrompt(suggestion);
                  }}
                  className="p-3 text-left rounded-xl bg-white/90 dark:bg-white/5 border border-slate-200 dark:border-white/5 hover:border-indigo-400 dark:hover:border-indigo-500/40 hover:bg-indigo-50/50 dark:hover:bg-white/10 transition-all text-xs text-slate-700 dark:text-slate-300 flex items-center justify-between group"
                >
                  <span>"{suggestion}"</span>
                  <Send className="w-3 h-3 text-indigo-600 dark:text-indigo-400 opacity-0 group-hover:opacity-100 transition-opacity" />
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg, index) => (
            <div
              key={msg.id}
              id={`message-${msg.id}`}
              style={searchMatch === msg.id ? { outline: '2px solid #6366f1', outlineOffset: 4 } : undefined}
              className={`flex gap-3 md:gap-4 max-w-4xl mx-auto ${
                msg.role === 'user' ? 'justify-end' : 'justify-start'
              }`}
            >
              {msg.role === 'assistant' && (
                <div className="w-8 h-8 rounded-xl bg-gradient-to-tr from-indigo-600 to-cyan-500 flex items-center justify-center text-white shrink-0 shadow-md">
                  <Bot className="w-4.5 h-4.5" />
                </div>
              )}

              <div
                className={`group relative rounded-2xl p-4 text-sm max-w-[85%] md:max-w-[80%] ${
                  msg.role === 'user'
                    ? 'bg-indigo-600 text-white rounded-br-none shadow-lg shadow-indigo-600/20'
                    : 'bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-white/10 text-slate-800 dark:text-slate-200 rounded-bl-none shadow-sm dark:shadow-md'
                }`}
              >
                {/* Content */}
                {msg.role === 'user' ? (
                  <p className="whitespace-pre-wrap">{msg.content}</p>
                ) : (
                  <div className="space-y-2">
                    <MarkdownRenderer content={msg.content} />

                    {/* Citation Cards / Badges */}
                    {msg.sources && msg.sources.length > 0 && (() => {
                      const uniqueSources = deduplicateSources(msg.sources);
                      return (
                        <div className="mt-4 pt-3 border-t border-slate-200 dark:border-white/10">
                          <p className="text-[11px] font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wider mb-2 flex items-center gap-1">
                            <BookOpen className="w-3 h-3 text-indigo-600 dark:text-indigo-400" />
                            Retrieved Sources ({uniqueSources.length})
                          </p>
                          <div className="flex flex-wrap gap-2">
                            {uniqueSources.map((src, sIdx) => (
                              <button
                                key={sIdx}
                                type="button"
                                title={src.filename}
                                onClick={() => {
                                  setCopiedCitation(false);
                                  setActiveCitation(src);
                                }}
                                className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-indigo-50 dark:bg-indigo-500/10 hover:bg-indigo-100 dark:hover:bg-indigo-500/20 border border-indigo-200 dark:border-indigo-500/20 text-indigo-700 dark:text-indigo-300 text-xs transition-colors"
                              >
                                <FileText className="w-3 h-3 shrink-0" />
                                <span className="truncate max-w-[180px]">{src.filename}</span>
                                {src.page && (
                                  <span className="text-[10px] bg-indigo-600 dark:bg-indigo-500/30 px-1.5 py-0.2 rounded text-white shrink-0">
                                    p.{src.page}
                                  </span>
                                )}
                              </button>
                            ))}
                          </div>
                        </div>
                      );
                    })()}
                  </div>
                )}

                {/* Response Controls */}
                {msg.role === 'assistant' && (
                  <div className="absolute top-2 right-2 flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                    {index === messages.length - 1 && !isSending && (
                      <button
                        onClick={handleRegenerateLast}
                        disabled={cannotSend}
                        className="p-1 text-slate-400 dark:text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
                        title="Regenerate answer"
                      >
                        <RotateCcw className="w-3.5 h-3.5" />
                      </button>
                    )}
                    <button
                      onClick={() => downloadMarkdownFile(`${currentTitle || 'answer'}_${msg.id}`, msg.content)}
                      className="p-1 text-slate-400 dark:text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
                      title="Download answer as Markdown (.md)"
                    >
                      <Download className="w-3.5 h-3.5" />
                    </button>
                    <button
                      onClick={() => copyToClipboard(msg.content, msg.id)}
                      className="p-1 text-slate-400 dark:text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
                      title="Copy response"
                    >
                      {copiedId === msg.id ? (
                        <Check className="w-3.5 h-3.5 text-emerald-500 dark:text-emerald-400" />
                      ) : (
                        <Copy className="w-3.5 h-3.5" />
                      )}
                    </button>
                  </div>
                )}
              </div>

              {msg.role === 'user' && (
                <div className="w-8 h-8 rounded-xl bg-slate-200 dark:bg-slate-800 border border-slate-300 dark:border-white/10 flex items-center justify-center text-slate-700 dark:text-slate-300 shrink-0">
                  <UserIcon className="w-4.5 h-4.5" />
                </div>
              )}
            </div>
          ))
        )}

        {isSending && messages.at(-1)?.role !== 'assistant' && (
          <div className="flex gap-4 max-w-4xl mx-auto items-center">
            <div className="w-8 h-8 rounded-xl bg-gradient-to-tr from-indigo-600 to-cyan-500 flex items-center justify-center text-white shrink-0 animate-pulse">
              <Bot className="w-4.5 h-4.5" />
            </div>
            <div className="px-4 py-3 rounded-2xl bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-white/10 text-xs text-slate-500 dark:text-slate-400 flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-indigo-500 dark:bg-indigo-400 animate-ping" />
              Retrieving relevant vectors & generating response...
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Input Form Footer */}
      <div className="p-4 border-t border-slate-200 dark:border-white/10 bg-white/95 dark:bg-slate-900/90 shrink-0 space-y-2">
        {scopeBlocked && !loadingDocuments && (
          <div role="alert" className="max-w-4xl mx-auto text-sm text-amber-800 dark:text-amber-300">
            {hasLoadedDocuments
              ? 'The selected document or folder is unavailable. Choose another chat context to continue.'
              : 'Could not check the selected context.'}
            <button type="button" className="ml-2 underline" onClick={() => void fetchDocuments(undefined, 0, true)}>
              Refresh documents
            </button>
          </div>
        )}
        {error && (
          <div className="max-w-4xl mx-auto p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 text-xs flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
            {failedPrompt && (
              <button
                type="button"
                className="shrink-0 underline"
                onClick={() => {
                  setInputPrompt((draft) => draft && draft !== failedPrompt ? failedPrompt + '\n' + draft : failedPrompt);
                  clearError();
                }}
              >
                Restore question
              </button>
            )}
            <button onClick={clearError} className="p-0.5 hover:text-slate-900 dark:hover:text-white" aria-label="Dismiss error">
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}
        <div className="max-w-4xl mx-auto flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-medium text-slate-400 dark:text-slate-500 mr-1">
            Quick Modes:
          </span>
          {QUICK_MODES.map((mode) => {
            const Icon = mode.icon;
            const hasIndexedDocs = documents.some((doc) => doc.status === 'indexed');
            return (
              <button
                key={mode.id}
                type="button"
                disabled={cannotSend || !hasIndexedDocs}
                onClick={() => void sendMessage(mode.prompt)}
                title={
                  hasIndexedDocs
                    ? mode.prompt
                    : 'Upload and index a document first to use Quick Modes'
                }
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium bg-slate-100 dark:bg-white/5 hover:bg-indigo-50 dark:hover:bg-indigo-500/15 text-slate-700 dark:text-slate-300 hover:text-indigo-700 dark:hover:text-indigo-300 border border-slate-200 dark:border-white/10 hover:border-indigo-300 dark:hover:border-indigo-500/30 transition-colors disabled:opacity-40 disabled:pointer-events-none"
              >
                <Icon className="w-3 h-3 text-indigo-600 dark:text-indigo-400" />
                <span>{mode.label}</span>
              </button>
            );
          })}
        </div>

        <form onSubmit={handleSend} className="max-w-4xl mx-auto relative flex items-end gap-2">
          <div className="relative flex-1 bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-white/15 rounded-2xl focus-within:border-indigo-500 transition-colors shadow-inner">
            <textarea
              rows={1}
              value={inputPrompt}
              onChange={(e) => setInputPrompt(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Ask anything about your knowledge base... (Press Enter to send)"
              className="w-full px-4 py-3 rounded-2xl bg-transparent text-slate-900 dark:text-white placeholder-slate-400 dark:placeholder-slate-500 text-sm focus:outline-none resize-none max-h-32 min-h-[48px]"
            />
          </div>

          <button
            type="submit"
            disabled={!inputPrompt.trim() || cannotSend}
            className="w-12 h-12 rounded-2xl bg-gradient-to-r from-indigo-600 to-indigo-500 text-white flex items-center justify-center glow-btn disabled:opacity-40 transition-all shrink-0 shadow-lg shadow-indigo-600/30"
          >
            <Send className="w-5 h-5" />
          </button>
        </form>
      </div>

      {/* Source Citation Modal / Drawer */}
      {activeCitation && (
        <div
          onClick={() => {
            setActiveCitation(null);
            setCopiedCitation(false);
          }}
          className="fixed inset-0 z-50 bg-black/50 dark:bg-black/60 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="glass-panel w-full max-w-xl rounded-2xl p-6 border border-slate-200 dark:border-white/10 shadow-2xl relative space-y-4 overflow-hidden"
          >
            <div className="flex items-start justify-between gap-4 pb-3 border-b border-slate-200 dark:border-white/10">
              <div className="flex items-start gap-2.5 min-w-0 flex-1 text-indigo-600 dark:text-indigo-400">
                <BookOpen className="w-5 h-5 shrink-0 mt-0.5" />
                <h3 className="font-bold text-slate-900 dark:text-white text-sm sm:text-base leading-snug break-words">
                  {activeCitation.filename}
                </h3>
              </div>
              <button
                type="button"
                aria-label="Close source preview"
                onClick={() => {
                  setActiveCitation(null);
                  setCopiedCitation(false);
                }}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-white/10 transition-colors shrink-0"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-2.5">
              <div className="flex items-center justify-between text-xs">
                <span className="px-2.5 py-0.5 rounded-full bg-indigo-50 dark:bg-indigo-500/15 text-indigo-700 dark:text-indigo-300 font-semibold border border-indigo-200 dark:border-indigo-500/25">
                  Page {activeCitation.page || 'N/A'}
                </span>
                <span className="text-[11px] text-emerald-600 dark:text-emerald-400 font-medium">
                  Source Excerpt
                </span>
              </div>
              <div className="p-4 rounded-xl bg-slate-50 dark:bg-slate-950/80 border border-slate-200 dark:border-white/10 text-sm leading-relaxed text-slate-700 dark:text-slate-200 max-h-72 overflow-y-auto whitespace-pre-wrap">
                {cleanCitationText(activeCitation.content)}
              </div>
            </div>

            <div className="pt-2 flex items-center justify-between gap-3">
              <button
                type="button"
                onClick={() => {
                  navigator.clipboard.writeText(cleanCitationText(activeCitation.content));
                  setCopiedCitation(true);
                  setTimeout(() => setCopiedCitation(false), 2000);
                }}
                className="px-3.5 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 text-xs font-medium flex items-center gap-1.5 transition-colors"
              >
                {copiedCitation ? (
                  <Check className="w-3.5 h-3.5 text-emerald-500" />
                ) : (
                  <Copy className="w-3.5 h-3.5" />
                )}
                <span>{copiedCitation ? 'Copied!' : 'Copy Excerpt'}</span>
              </button>

              <button
                type="button"
                onClick={() => {
                  setActiveCitation(null);
                  setCopiedCitation(false);
                }}
                className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium transition-colors"
              >
                Close Preview
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
