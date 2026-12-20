import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Search,
  FileText,
  MessageSquare,
  CornerDownLeft,
  X,
  Folder,
  LayoutDashboard,
  History as HistoryIcon,
  Settings as SettingsIcon,
  Sparkles,
} from 'lucide-react';
import { searchService, type GlobalSearchResponse } from '../../services/search';
import { useChatStore } from '../../store/chatStore';

interface GlobalSearchModalProps {
  isOpen: boolean;
  onClose: () => void;
}

interface SearchActionItem {
  key: string;
  group: string;
  title: string;
  subtitle?: string;
  badge?: string;
  icon: 'doc' | 'chat' | 'message' | 'nav';
  onSelect: () => void;
}

export const GlobalSearchModal: React.FC<GlobalSearchModalProps> = ({ isOpen, onClose }) => {
  const navigate = useNavigate();
  const { selectConversation, startNewChat, setSelectedDocumentId } = useChatStore();

  const [query, setQuery] = useState('');
  const [results, setResults] = useState<GlobalSearchResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeIndex, setActiveIndex] = useState(0);

  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (isOpen) {
      setQuery('');
      setResults(null);
      setError(null);
      setActiveIndex(0);
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    const trimmed = query.trim();
    if (!trimmed) {
      setResults(null);
      setIsLoading(false);
      setError(null);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setError(null);

    const timer = setTimeout(async () => {
      try {
        const data = await searchService.search(trimmed, controller.signal);
        if (!controller.signal.aborted) {
          setResults(data);
          setActiveIndex(0);
          setIsLoading(false);
        }
      } catch (err: any) {
        if (controller.signal.aborted || err.name === 'CanceledError') return;
        setError('Search failed. Please try again.');
        setIsLoading(false);
      }
    }, 180);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query, isOpen]);

  const items: SearchActionItem[] = useMemo(() => {
    const trimmed = query.trim();
    if (!trimmed) {
      return [
        {
          key: 'nav-chat',
          group: 'Quick Navigation',
          title: 'Start New AI Chat',
          subtitle: 'Ask questions across your documents',
          icon: 'nav',
          onSelect: () => {
            startNewChat();
            navigate('/chat');
            onClose();
          },
        },
        {
          key: 'nav-docs',
          group: 'Quick Navigation',
          title: 'Knowledge Base Documents',
          subtitle: 'Upload PDF, DOCX, TXT, MD, or Web/YouTube URLs',
          icon: 'doc',
          onSelect: () => {
            navigate('/documents');
            onClose();
          },
        },
        {
          key: 'nav-history',
          group: 'Quick Navigation',
          title: 'Conversation History',
          subtitle: 'Browse, resume, or export past chats',
          icon: 'chat',
          onSelect: () => {
            navigate('/history');
            onClose();
          },
        },
        {
          key: 'nav-dashboard',
          group: 'Quick Navigation',
          title: 'Dashboard',
          subtitle: 'Overview & recent activity',
          icon: 'nav',
          onSelect: () => {
            navigate('/dashboard');
            onClose();
          },
        },
        {
          key: 'nav-settings',
          group: 'Quick Navigation',
          title: 'Settings',
          subtitle: 'Profile, password & preferences',
          icon: 'nav',
          onSelect: () => {
            navigate('/settings');
            onClose();
          },
        },
      ];
    }

    if (!results) return [];

    const list: SearchActionItem[] = [];

    results.documents.forEach((doc) => {
      list.push({
        key: `doc-${doc.id}`,
        group: 'Documents',
        title: doc.filename,
        subtitle: doc.status === 'indexed' ? 'Open in AI Chat' : `Status: ${doc.status}`,
        badge: doc.folder || `${doc.page_count} pages`,
        icon: 'doc',
        onSelect: () => {
          if (doc.status === 'indexed') {
            startNewChat();
            setSelectedDocumentId(doc.id);
            navigate('/chat');
          } else {
            navigate('/documents');
          }
          onClose();
        },
      });
    });

    results.conversations.forEach((conv) => {
      list.push({
        key: `conv-${conv.id}`,
        group: 'Conversations',
        title: conv.title,
        subtitle: `Updated ${new Date(conv.updated_at).toLocaleDateString()}`,
        icon: 'chat',
        onSelect: () => {
          void selectConversation(conv.id);
          navigate('/chat');
          onClose();
        },
      });
    });

    results.messages.forEach((msg) => {
      list.push({
        key: `msg-${msg.id}`,
        group: 'Message Matches',
        title: msg.conversation_title,
        subtitle: msg.snippet,
        badge: msg.role === 'user' ? 'You' : 'AI',
        icon: 'message',
        onSelect: () => {
          void selectConversation(msg.conversation_id, msg.id);
          navigate('/chat');
          onClose();
        },
      });
    });

    return list;
  }, [query, results, navigate, onClose, selectConversation, setSelectedDocumentId, startNewChat]);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        setActiveIndex((prev) => (items.length > 0 ? (prev + 1) % items.length : 0));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setActiveIndex((prev) => (items.length > 0 ? (prev - 1 + items.length) % items.length : 0));
      } else if (e.key === 'Enter' && items[activeIndex]) {
        e.preventDefault();
        items[activeIndex].onSelect();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, items, activeIndex, onClose]);

  if (!isOpen) return null;

  const grouped: { name: string; entries: { item: SearchActionItem; index: number }[] }[] = [];
  items.forEach((item, idx) => {
    let group = grouped.find((g) => g.name === item.group);
    if (!group) {
      group = { name: item.group, entries: [] };
      grouped.push(group);
    }
    group.entries.push({ item, index: idx });
  });

  const renderIcon = (item: SearchActionItem) => {
    if (item.icon === 'doc') return <FileText className="w-4 h-4 text-indigo-500" />;
    if (item.icon === 'chat') return <MessageSquare className="w-4 h-4 text-cyan-500" />;
    if (item.icon === 'message') return <Sparkles className="w-4 h-4 text-purple-500" />;
    if (item.key === 'nav-dashboard') return <LayoutDashboard className="w-4 h-4 text-indigo-500" />;
    if (item.key === 'nav-history') return <HistoryIcon className="w-4 h-4 text-cyan-500" />;
    if (item.key === 'nav-settings') return <SettingsIcon className="w-4 h-4 text-slate-500" />;
    return <Sparkles className="w-4 h-4 text-indigo-500" />;
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-black/50 dark:bg-black/70 backdrop-blur-sm flex items-start justify-center pt-[12vh] px-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-2xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-white/10 shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Search Input */}
        <div className="flex items-center gap-3 px-4 py-3.5 border-b border-slate-200 dark:border-white/10">
          <Search className="w-4.5 h-4.5 text-slate-400 shrink-0" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActiveIndex(0);
            }}
            placeholder="Search documents, folders, chat titles, or message text..."
            className="w-full bg-transparent text-sm text-slate-900 dark:text-white placeholder-slate-400 dark:placeholder-slate-500 focus:outline-none"
          />
          {isLoading && (
            <span className="w-4 h-4 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin shrink-0" />
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label="Close search"
            className="p-1 rounded-lg text-slate-400 hover:text-slate-900 dark:hover:text-white"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Results List */}
        <div className="max-h-[55vh] overflow-y-auto p-2 space-y-3">
          {error ? (
            <div className="p-6 text-center text-xs text-red-500 dark:text-red-400">{error}</div>
          ) : query.trim() && !isLoading && items.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500 dark:text-slate-400">
              No matching documents or conversations found for "{query.trim()}".
            </div>
          ) : (
            grouped.map((group) => (
              <div key={group.name} className="space-y-1">
                <p className="px-3 pt-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500">
                  {group.name}
                </p>
                {group.entries.map(({ item, index }) => {
                  const isActive = index === activeIndex;
                  return (
                    <button
                      key={item.key}
                      type="button"
                      onMouseEnter={() => setActiveIndex(index)}
                      onClick={item.onSelect}
                      className={`w-full text-left px-3 py-2.5 rounded-xl flex items-center justify-between gap-3 transition-colors ${
                        isActive
                          ? 'bg-indigo-50 dark:bg-indigo-500/15 text-slate-900 dark:text-white'
                          : 'hover:bg-slate-50 dark:hover:bg-white/5 text-slate-700 dark:text-slate-300'
                      }`}
                    >
                      <div className="flex items-start gap-3 min-w-0">
                        <div className="mt-0.5 shrink-0">{renderIcon(item)}</div>
                        <div className="min-w-0">
                          <p className="text-xs font-semibold truncate text-slate-900 dark:text-white">
                            {item.title}
                          </p>
                          {item.subtitle && (
                            <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate">
                              {item.subtitle}
                            </p>
                          )}
                        </div>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        {item.badge && (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-100 dark:bg-white/10 text-[10px] font-medium text-slate-600 dark:text-slate-300">
                            {item.icon === 'doc' && <Folder className="w-2.5 h-2.5" />}
                            {item.badge}
                          </span>
                        )}
                        {isActive && <CornerDownLeft className="w-3.5 h-3.5 text-indigo-500" />}
                      </div>
                    </button>
                  );
                })}
              </div>
            ))
          )}
        </div>

        {/* Footer Hints */}
        <div className="px-4 py-2 border-t border-slate-200 dark:border-white/10 bg-slate-50 dark:bg-slate-950/60 flex items-center justify-between text-[11px] text-slate-400">
          <div className="flex items-center gap-3">
            <span>↑↓ Navigate</span>
            <span>↵ Open</span>
            <span>Esc Close</span>
          </div>
          <span>Ctrl + K</span>
        </div>
      </div>
    </div>
  );
};
