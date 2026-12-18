import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Bot, User as UserIcon, BookOpen, FileText, AlertCircle, Lock } from 'lucide-react';
import { chatService } from '../services/chat';
import type { SharedConversation } from '../types';
import { MarkdownRenderer } from '../components/common/MarkdownRenderer';
import { ThemeToggle } from '../components/common/ThemeToggle';

export const SharedChat: React.FC = () => {
  const { token } = useParams<{ token: string }>();
  const [data, setData] = useState<SharedConversation | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) {
      setError('Invalid share link.');
      setIsLoading(false);
      return;
    }
    let active = true;
    chatService
      .getSharedConversation(token)
      .then((res) => {
        if (active) {
          setData(res);
          setIsLoading(false);
        }
      })
      .catch((err: any) => {
        if (active) {
          setError(err.response?.data?.detail || 'This shared conversation could not be found or was revoked.');
          setIsLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [token]);

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-[#0B0F19] text-slate-900 dark:text-slate-100 transition-colors">
      <header className="h-16 border-b border-slate-200 dark:border-white/10 bg-white/80 dark:bg-slate-900/60 backdrop-blur-md px-4 md:px-8 flex items-center justify-between sticky top-0 z-20">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-indigo-600 to-cyan-500 flex items-center justify-center shadow-lg shadow-indigo-500/20 shrink-0">
            <Bot className="w-5 h-5 text-white" />
          </div>
          <div className="min-w-0">
            <h1 className="font-bold text-slate-900 dark:text-white text-sm md:text-base truncate">
              {data?.title || 'Shared Conversation'}
            </h1>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 flex items-center gap-1">
              <Lock className="w-3 h-3" /> Read-only shared link
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <ThemeToggle />
          <Link
            to="/login"
            className="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium shadow-md shadow-indigo-600/20 transition-colors"
          >
            Open App
          </Link>
        </div>
      </header>

      <main className="max-w-4xl mx-auto p-4 md:p-8 space-y-6">
        {isLoading ? (
          <div className="p-12 text-center text-slate-500 text-sm flex items-center justify-center gap-2">
            <span className="w-4 h-4 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin" />
            Loading shared conversation...
          </div>
        ) : error ? (
          <div className="glass-panel p-8 rounded-2xl border border-red-500/20 text-center space-y-3">
            <AlertCircle className="w-8 h-8 text-red-500 mx-auto" />
            <p className="text-sm font-semibold text-slate-900 dark:text-white">{error}</p>
            <Link
              to="/login"
              className="inline-block px-4 py-2 rounded-xl bg-indigo-600 text-white text-xs font-medium"
            >
              Go to Sign In
            </Link>
          </div>
        ) : (
          <div className="space-y-6">
            {data?.messages.map((msg) => (
              <div
                key={msg.id}
                className={`flex gap-3 md:gap-4 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                {msg.role === 'assistant' && (
                  <div className="w-8 h-8 rounded-xl bg-gradient-to-tr from-indigo-600 to-cyan-500 flex items-center justify-center text-white shrink-0 shadow-md">
                    <Bot className="w-4.5 h-4.5" />
                  </div>
                )}

                <div
                  className={`rounded-2xl p-4 text-sm max-w-[85%] md:max-w-[80%] ${
                    msg.role === 'user'
                      ? 'bg-indigo-600 text-white rounded-br-none shadow-lg shadow-indigo-600/20'
                      : 'bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-white/10 text-slate-800 dark:text-slate-200 rounded-bl-none shadow-sm'
                  }`}
                >
                  {msg.role === 'user' ? (
                    <p className="whitespace-pre-wrap">{msg.content}</p>
                  ) : (
                    <div className="space-y-2">
                      <MarkdownRenderer content={msg.content} />
                      {msg.sources && msg.sources.length > 0 && (
                        <div className="mt-3 pt-2.5 border-t border-slate-200 dark:border-white/10">
                          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider mb-1.5 flex items-center gap-1">
                            <BookOpen className="w-3 h-3 text-indigo-500" />
                            Sources ({msg.sources.length})
                          </p>
                          <div className="flex flex-wrap gap-1.5">
                            {msg.sources.map((src, idx) => (
                              <span
                                key={idx}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-indigo-50 dark:bg-indigo-500/10 border border-indigo-200 dark:border-indigo-500/20 text-indigo-700 dark:text-indigo-300 text-[11px]"
                              >
                                <FileText className="w-3 h-3" />
                                {src.filename}
                                {src.page ? ` (p.${src.page})` : ''}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {msg.role === 'user' && (
                  <div className="w-8 h-8 rounded-xl bg-slate-200 dark:bg-slate-800 border border-slate-300 dark:border-white/10 flex items-center justify-center text-slate-700 dark:text-slate-300 shrink-0">
                    <UserIcon className="w-4.5 h-4.5" />
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </main>
    </div>
  );
};
