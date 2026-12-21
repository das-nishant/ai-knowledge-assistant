import React, { useEffect } from 'react';
import { NavLink, useNavigate } from 'react-router-dom';
import { useChatStore } from '../../store/chatStore';
import {
  LayoutDashboard,
  MessageSquare,
  FileText,
  History,
  Settings,
  Trash2,
  Plus,
  Sparkles,
  X,
} from 'lucide-react';

interface SidebarProps {
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({ mobileOpen, onCloseMobile }) => {
  const navigate = useNavigate();
  const {
    conversations,
    conversationCount,
    conversationsFailed,
    isLoadingConversations,
    currentConversationId,
    fetchConversations,
    selectConversation,
    startNewChat,
    deleteConversation,
    deletionErrors,
  } = useChatStore();

  useEffect(() => {
    fetchConversations();
  }, [fetchConversations]);

  const handleNewChat = () => {
    startNewChat();
    navigate('/chat');
    if (onCloseMobile) onCloseMobile();
  };

  const handleSelectConv = (id: number) => {
    selectConversation(id);
    navigate('/chat');
    if (onCloseMobile) onCloseMobile();
  };

  const navItems = [
    { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
    { to: '/chat', label: 'AI Chat', icon: MessageSquare },
    { to: '/documents', label: 'Knowledge Base', icon: FileText },
    { to: '/history', label: 'Chat History', icon: History },
    { to: '/settings', label: 'Settings', icon: Settings },
  ];

  const content = (
    <div className="flex flex-col h-full bg-white/95 dark:bg-slate-900/90 backdrop-blur-xl border-r border-slate-200 dark:border-white/10 w-64 p-4 text-slate-700 dark:text-slate-300 transition-colors">
      {/* Mobile close button */}
      <div className="flex items-center justify-between md:hidden mb-4 pb-2 border-b border-slate-200 dark:border-white/10">
        <span className="font-semibold text-slate-900 dark:text-white">Menu</span>
        <button onClick={onCloseMobile} className="p-1 text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white">
          <X className="w-5 h-5" />
        </button>
      </div>

      {/* New Chat Button */}
      <button
        onClick={handleNewChat}
        className="w-full flex items-center justify-center gap-2.5 px-4 py-3 rounded-xl bg-gradient-to-r from-indigo-600 to-indigo-500 text-white font-medium shadow-lg shadow-indigo-600/25 hover:from-indigo-500 hover:to-indigo-400 transition-all glow-btn mb-6"
      >
        <Plus className="w-5 h-5" />
        <span>New Chat</span>
      </button>

      {/* Main Nav Links */}
      <div className="space-y-1 mb-6">
        <p className="px-3 text-[11px] font-semibold text-slate-400 dark:text-slate-500 uppercase tracking-wider mb-2">
          Navigation
        </p>
        {navItems.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              onClick={onCloseMobile}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 py-2.5 rounded-lg font-medium text-sm transition-all ${
                  isActive
                    ? 'bg-indigo-50 dark:bg-indigo-600/20 text-indigo-700 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-500/30 shadow-sm'
                    : 'hover:bg-slate-100 dark:hover:bg-white/5 hover:text-slate-900 dark:hover:text-slate-100 text-slate-600 dark:text-slate-400'
                }`
              }
            >
              <Icon className="w-4.5 h-4.5" />
              <span>{item.label}</span>
            </NavLink>
          );
        })}
      </div>

      {/* Recent Chats Section */}
      <div className="flex-1 flex flex-col min-h-0">
        <div className="flex items-center justify-between px-3 mb-2">
          <p className="text-[11px] font-semibold text-slate-400 dark:text-slate-500 uppercase tracking-wider">
            Recent Chats
          </p>
          <span className="text-[10px] bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 rounded text-slate-500 dark:text-slate-400">
            {conversationsFailed || isLoadingConversations ? '—' : conversationCount}
          </span>
        </div>

        <div className="flex-1 overflow-y-auto space-y-1 pr-1">
          {conversationsFailed ? (
            <button className="text-xs px-3 py-4 underline" onClick={() => fetchConversations()}>
              Retry recent chats
            </button>
          ) : conversations.length === 0 ? (
            <p className="text-xs text-slate-400 dark:text-slate-500 px-3 py-4 text-center italic">
              {isLoadingConversations ? 'Loading chats…' : 'No conversations yet'}
            </p>
          ) : (
            conversations.slice(0, 10).map((conv) => {
              const isSelected = currentConversationId === conv.id;
              return (
                <div
                  key={conv.id}
                  onClick={() => handleSelectConv(conv.id)}
                  className={`group relative flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium cursor-pointer transition-all ${
                    isSelected
                      ? 'bg-indigo-50 dark:bg-indigo-500/15 text-indigo-700 dark:text-indigo-200 border border-indigo-200 dark:border-indigo-500/25'
                      : 'hover:bg-slate-100 dark:hover:bg-white/5 text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                  }`}
                >
                  <div className="flex items-center gap-2 truncate pr-6">
                    <MessageSquare className="w-3.5 h-3.5 shrink-0 opacity-60" />
                    <div className="min-w-0">
                      <div className="truncate">{conv.title || "New Conversation"}</div>
                      {deletionErrors[conv.id] && (
                        <div className="whitespace-normal text-red-600 dark:text-red-400">{deletionErrors[conv.id]}</div>
                      )}
                    </div>
                  </div>

                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      deleteConversation(conv.id);
                    }}
                    title="Delete Chat"
                    className="opacity-0 group-hover:opacity-100 p-1 text-slate-400 hover:text-red-500 dark:text-slate-500 dark:hover:text-red-400 transition-opacity"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              );
            })
          )}
        </div>
      </div>

      {/* Footer Info */}
      <div className="pt-4 border-t border-slate-200 dark:border-white/10 mt-auto text-[11px] text-slate-500 flex items-center justify-center">
        <span className="flex items-center gap-1 text-indigo-600 dark:text-indigo-400 font-medium">
          <Sparkles className="w-3 h-3" /> AI Powered
        </span>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop Sidebar */}
      <aside className="hidden md:block shrink-0">{content}</aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 md:hidden flex">
          <div
            className="fixed inset-0 bg-black/50 dark:bg-black/60 backdrop-blur-sm"
            onClick={onCloseMobile}
          />
          <div className="relative z-50">{content}</div>
        </div>
      )}
    </>
  );
};
