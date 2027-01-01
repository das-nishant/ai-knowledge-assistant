import { authStorage } from '../services/authStorage';
import { passwordLengthError, passwordHint } from '../utils/password';
import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuthStore } from '../store/authStore';
import { useChatStore } from '../store/chatStore';
import { useThemeStore } from '../store/themeStore';
import {
  Settings as SettingsIcon,
  User as UserIcon,
  LogOut,
  Lock,
  AlertTriangle,
  Eye,
  EyeOff,
  CheckCircle2,
  XCircle,
  Sun,
  Moon,
  Palette,
  Mail,
  Gauge,
} from 'lucide-react';
import { authService } from '../services/auth';
import { chatService } from '../services/chat';
import type { UserUsage } from '../types';

export const Settings: React.FC = () => {
  const { user, logout, updateUser } = useAuthStore();
  const { clearAllConversations } = useChatStore();
  const { theme, setTheme } = useThemeStore();

  const timersRef = useRef<Record<string, ReturnType<typeof setTimeout>>>({});

  const scheduleReset = (key: string, fn: () => void, delayMs: number) => {
    if (timersRef.current[key]) {
      clearTimeout(timersRef.current[key]);
    }
    timersRef.current[key] = setTimeout(fn, delayMs);
  };

  useEffect(() => {
    const timers = timersRef.current;
    return () => {
      Object.values(timers).forEach(clearTimeout);
    };
  }, []);

  // ── Usage & Quotas ────────────────────────────────────────
  const [usage, setUsage] = useState<UserUsage | null>(null);

  useEffect(() => {
    let active = true;
    authService.getUsage().then((data) => {
      if (active) setUsage(data);
    }).catch(() => {});
    return () => { active = false; };
  }, []);

  // ── Email Verification ────────────────────────────────────
  const [verifyStatus, setVerifyStatus] = useState<'idle' | 'sending' | 'sent' | 'err'>('idle');
  const [verifyMsg, setVerifyMsg] = useState('');
  const [devVerifyUrl, setDevVerifyUrl] = useState('');

  const handleSendVerification = async () => {
    setVerifyStatus('sending');
    setVerifyMsg('');
    setDevVerifyUrl('');
    try {
      const res = await authService.resendVerification();
      setVerifyStatus('sent');
      setVerifyMsg(res.message);
      if (res.dev_verify_url) {
        setDevVerifyUrl(res.dev_verify_url);
      }
    } catch (e: any) {
      setVerifyStatus('err');
      setVerifyMsg(e.response?.data?.detail || 'Failed to send verification link.');
    }
  };

  // ── Edit Profile ──────────────────────────────────────────
  const [name, setName] = useState(user?.name || '');
  const [nameStatus, setNameStatus] = useState<'idle' | 'saving' | 'ok' | 'err'>('idle');
  const [nameMsg, setNameMsg] = useState('');

  useEffect(() => {
    if (user?.name) {
      setName(user.name);
    }
  }, [user?.name]);

  const handleSaveName = async () => {
    const trimmed = name.trim();
    if (trimmed.length < 2) {
      setNameStatus('err');
      setNameMsg('Name must be at least 2 characters.');
      scheduleReset('name', () => setNameStatus('idle'), 3000);
      return;
    }
    if (trimmed === user?.name) return;
    setNameStatus('saving');
    try {
      const updated = await authService.updateProfile(trimmed);
      updateUser(updated);
      setNameStatus('ok');
      setNameMsg('Name updated successfully.');
    } catch (e: any) {
      setNameStatus('err');
      setNameMsg(e.response?.data?.detail || 'Failed to update name.');
    }
    scheduleReset('name', () => setNameStatus('idle'), 3000);
  };

  // ── Change Password ───────────────────────────────────────
  const [currentPw, setCurrentPw] = useState('');
  const [newPw, setNewPw] = useState('');
  const [confirmPw, setConfirmPw] = useState('');
  const [showCurrentPw, setShowCurrentPw] = useState(false);
  const [showNewPw, setShowNewPw] = useState(false);
  const [showConfirmPw, setShowConfirmPw] = useState(false);
  const [pwStatus, setPwStatus] = useState<'idle' | 'saving' | 'ok' | 'err'>('idle');
  const [pwMsg, setPwMsg] = useState('');

  const handleChangePassword = async () => {
    if (!currentPw || !newPw || !confirmPw) {
      setPwStatus('err');
      setPwMsg('Please fill in all password fields.');
      return;
    }
    const lengthError = passwordLengthError(newPw);
    if (lengthError) {
      setPwStatus('err');
      setPwMsg(lengthError);
      return;
    }
    if (newPw !== confirmPw) {
      setPwStatus('err');
      setPwMsg('New passwords do not match.');
      return;
    }
    setPwStatus('saving');
    try {
      const previous = useAuthStore.getState().sessionId;
      const result = await authService.changePassword(currentPw, newPw);
      const session = useAuthStore.getState();
      if (!session.user || previous !== session.sessionId || previous !== authStorage.getItem('sessionId')) return;
      session.login(result.session_id, session.user);
      setPwStatus('ok');
      setPwMsg('Password changed successfully.');
      setCurrentPw('');
      setNewPw('');
      setConfirmPw('');
    } catch (e: any) {
      setPwStatus('err');
      setPwMsg(e.response?.data?.detail || 'Failed to change password.');
    }
    scheduleReset('pw', () => setPwStatus('idle'), 4000);
  };

  // ── Clear All Conversations ───────────────────────────────
  const [confirmClear, setConfirmClear] = useState(false);
  const [clearStatus, setClearStatus] = useState<'idle' | 'clearing' | 'ok' | 'err'>('idle');
  const [clearMsg, setClearMsg] = useState('');

  const handleClearAll = async () => {
    if (!confirmClear) {
      setConfirmClear(true);
      return;
    }
    setClearStatus('clearing');
    try {
      await chatService.clearAllConversations();
      clearAllConversations();
      setClearStatus('ok');
      setClearMsg('All conversations cleared.');
      setConfirmClear(false);
    } catch (e: any) {
      setClearStatus('err');
      setClearMsg(e.response?.data?.detail || 'Failed to clear conversations.');
    }
    scheduleReset('clear', () => setClearStatus('idle'), 3000);
  };

  // ── Shared input style ────────────────────────────────────
  const inputCls =
    'w-full bg-white dark:bg-white/5 border border-slate-200 dark:border-white/10 rounded-xl px-4 py-2.5 text-sm text-slate-900 dark:text-white placeholder-slate-400 dark:placeholder-slate-500 focus:outline-none focus:border-indigo-500/60 focus:ring-1 focus:ring-indigo-500/40 transition-all';

  const StatusLine = ({ status, msg }: { status: string; msg: string }) =>
    status === 'ok' ? (
      <p className="text-xs text-emerald-600 dark:text-emerald-400 flex items-center gap-1 mt-1">
        <CheckCircle2 className="w-3.5 h-3.5" /> {msg}
      </p>
    ) : status === 'err' ? (
      <p className="text-xs text-red-600 dark:text-red-400 flex items-center gap-1 mt-1">
        <XCircle className="w-3.5 h-3.5" /> {msg}
      </p>
    ) : null;

  return (
    <div className="max-w-2xl mx-auto space-y-6">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold text-slate-900 dark:text-white tracking-tight flex items-center gap-2">
          <SettingsIcon className="w-6 h-6 text-purple-600 dark:text-purple-400" />
          Settings
        </h1>
        <p className="text-slate-600 dark:text-slate-400 text-sm mt-0.5">Manage your account and preferences.</p>
      </div>

      {/* ── User Profile Card ──────────────────────────────── */}
      <div className="glass-panel p-6 rounded-2xl border border-slate-200 dark:border-white/10 space-y-4">
        <div className="flex items-center gap-4">
          <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-indigo-600 to-cyan-500 flex items-center justify-center text-white text-xl font-bold shadow-lg shadow-indigo-500/20">
            {user?.name ? user.name.charAt(0).toUpperCase() : <UserIcon className="w-6 h-6" />}
          </div>
          <div>
            <h3 className="text-lg font-bold text-slate-900 dark:text-white">{user?.name}</h3>
            <p className="text-xs text-slate-500 dark:text-slate-400">{user?.email}</p>
            <div className="flex flex-wrap items-center gap-2 mt-1">
              <span className="inline-block text-[10px] bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 px-2 py-0.5 rounded-full font-semibold">
                Active Member
              </span>
              {user?.is_verified ? (
                <span className="inline-flex items-center gap-1 text-[10px] bg-cyan-500/10 text-cyan-600 dark:text-cyan-400 border border-cyan-500/20 px-2 py-0.5 rounded-full font-semibold">
                  <CheckCircle2 className="w-3 h-3" /> Email Verified
                </span>
              ) : (
                <button
                  type="button"
                  disabled={verifyStatus === 'sending'}
                  onClick={handleSendVerification}
                  className="inline-flex items-center gap-1 text-[10px] bg-amber-500/10 hover:bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/30 px-2.5 py-0.5 rounded-full font-semibold transition-colors cursor-pointer disabled:opacity-50"
                >
                  <Mail className="w-3 h-3" />
                  {verifyStatus === 'sending' ? 'Sending...' : 'Verify Email'}
                </button>
              )}
            </div>
          </div>
        </div>

        {verifyStatus !== 'idle' && (
          <div
            className={`p-3 rounded-xl text-xs space-y-1.5 ${
              verifyStatus === 'err'
                ? 'bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400'
                : 'bg-indigo-500/10 border border-indigo-500/20 text-indigo-700 dark:text-indigo-300'
            }`}
          >
            <p>{verifyMsg}</p>
            {devVerifyUrl && (
              <Link
                to={(() => {
                  try {
                    const u = new URL(devVerifyUrl);
                    return u.pathname + u.search;
                  } catch {
                    return devVerifyUrl;
                  }
                })()}
                className="inline-block underline font-semibold"
              >
                Click here to verify email now (Local Dev)
              </Link>
            )}
          </div>
        )}

        <div className="grid grid-cols-2 gap-4 pt-4 border-t border-slate-200 dark:border-white/10 text-xs">
          <div>
            <p className="text-slate-500 uppercase font-semibold">User ID</p>
            <p className="text-slate-800 dark:text-slate-200 font-mono mt-0.5">{user?.id}</p>
          </div>
          <div>
            <p className="text-slate-500 uppercase font-semibold">Member Since</p>
            <p className="text-slate-800 dark:text-slate-200 mt-0.5">
              {user?.created_at ? new Date(user.created_at).toLocaleDateString() : 'Today'}
            </p>
          </div>
        </div>
      </div>

      {/* ── Usage & Quotas ─────────────────────────────────── */}
      {usage && (
        <div className="glass-panel p-6 rounded-2xl border border-slate-200 dark:border-white/10 space-y-4">
          <h3 className="font-bold text-slate-900 dark:text-white text-base flex items-center gap-2">
            <Gauge className="w-4 h-4 text-cyan-600 dark:text-cyan-400" />
            Usage & Quotas
          </h3>
          <div className="space-y-3 text-xs">
            <div>
              <div className="flex justify-between text-slate-600 dark:text-slate-300 mb-1">
                <span>Documents</span>
                <span className="font-semibold">{usage.documents_used} / {usage.documents_limit}</span>
              </div>
              <div className="h-2 rounded-full bg-slate-200 dark:bg-white/10 overflow-hidden">
                <div
                  className="h-full bg-indigo-500 rounded-full transition-all"
                  style={{ width: `${Math.min(100, Math.round((usage.documents_used / Math.max(1, usage.documents_limit)) * 100))}%` }}
                />
              </div>
            </div>

            <div>
              <div className="flex justify-between text-slate-600 dark:text-slate-300 mb-1">
                <span>Storage Used</span>
                <span className="font-semibold">
                  {(usage.storage_bytes_used / (1024 * 1024)).toFixed(2)} MB / {Math.round(usage.storage_bytes_limit / (1024 * 1024))} MB
                </span>
              </div>
              <div className="h-2 rounded-full bg-slate-200 dark:bg-white/10 overflow-hidden">
                <div
                  className="h-full bg-amber-500 rounded-full transition-all"
                  style={{ width: `${Math.min(100, Math.round((usage.storage_bytes_used / Math.max(1, usage.storage_bytes_limit)) * 100))}%` }}
                />
              </div>
            </div>

            <div>
              <div className="flex justify-between text-slate-600 dark:text-slate-300 mb-1">
                <span>Daily chat and summary attempts (UTC)</span>
                <span className="font-semibold">{usage.queries_today} / {usage.queries_daily_limit}</span>
              </div>
              <div className="h-2 rounded-full bg-slate-200 dark:bg-white/10 overflow-hidden">
                <div
                  className="h-full bg-cyan-500 rounded-full transition-all"
                  style={{ width: `${Math.min(100, Math.round((usage.queries_today / Math.max(1, usage.queries_daily_limit)) * 100))}%` }}
                />
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ── Appearance ─────────────────────────────────────── */}
      <div className="glass-panel p-6 rounded-2xl border border-slate-200 dark:border-white/10 space-y-4">
        <h3 className="font-bold text-slate-900 dark:text-white text-base flex items-center gap-2">
          <Palette className="w-4 h-4 text-purple-600 dark:text-purple-400" />
          Appearance
        </h3>
        <p className="text-xs text-slate-600 dark:text-slate-400">
          Choose your preferred interface theme. Your choice is saved automatically.
        </p>

        <div className="grid grid-cols-2 gap-3">
          <button
            type="button"
            onClick={() => setTheme('light')}
            className={`flex items-center justify-center gap-2 px-4 py-3 rounded-xl border text-xs font-semibold transition-all cursor-pointer ${
              theme === 'light'
                ? 'bg-indigo-600 text-white border-indigo-600 shadow-md shadow-indigo-600/20'
                : 'bg-slate-50 dark:bg-white/5 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-white/10 hover:bg-slate-100 dark:hover:bg-white/10'
            }`}
          >
            <Sun className="w-4 h-4" />
            <span>Light Mode</span>
          </button>

          <button
            type="button"
            onClick={() => setTheme('dark')}
            className={`flex items-center justify-center gap-2 px-4 py-3 rounded-xl border text-xs font-semibold transition-all cursor-pointer ${
              theme === 'dark'
                ? 'bg-indigo-600 text-white border-indigo-600 shadow-md shadow-indigo-600/20'
                : 'bg-slate-50 dark:bg-white/5 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-white/10 hover:bg-slate-100 dark:hover:bg-white/10'
            }`}
          >
            <Moon className="w-4 h-4" />
            <span>Dark Mode</span>
          </button>
        </div>
      </div>

      {/* ── Edit Profile ──────────────────────────────────── */}
      <div className="glass-panel p-6 rounded-2xl border border-slate-200 dark:border-white/10 space-y-4">
        <h3 className="font-bold text-slate-900 dark:text-white text-base flex items-center gap-2">
          <UserIcon className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
          Edit Profile
        </h3>

        <div className="space-y-3">
          <label className="block text-xs text-slate-600 dark:text-slate-400 font-medium">Display Name</label>
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Your name"
            className={inputCls}
          />
          <StatusLine status={nameStatus} msg={nameMsg} />
          <button
            onClick={handleSaveName}
            disabled={nameStatus === 'saving' || name.trim().length < 2 || name.trim() === user?.name}
            className="px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 disabled:cursor-not-allowed text-white text-xs font-semibold transition-all"
          >
            {nameStatus === 'saving' ? 'Saving…' : 'Save Name'}
          </button>
        </div>
      </div>

      {/* ── Change Password ───────────────────────────────── */}
      <div className="glass-panel p-6 rounded-2xl border border-slate-200 dark:border-white/10 space-y-4">
        <h3 className="font-bold text-slate-900 dark:text-white text-base flex items-center gap-2">
          <Lock className="w-4 h-4 text-cyan-600 dark:text-cyan-400" />
          Change Password
        </h3>

        <div className="space-y-3">
          {/* Current Password */}
          <div>
            <label className="block text-xs text-slate-600 dark:text-slate-400 font-medium mb-1">Current Password</label>
            <div className="relative">
              <input
                type={showCurrentPw ? 'text' : 'password'}
                value={currentPw}
                onChange={(e) => setCurrentPw(e.target.value)}
                placeholder="••••••••"
                className={`${inputCls} pr-10`}
              />
              <button
                type="button"
                onClick={() => setShowCurrentPw((v) => !v)}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 transition-colors"
                aria-label={showCurrentPw ? 'Hide current password' : 'Show current password'}
              >
                {showCurrentPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>
          </div>

          {/* New Password */}
          <div>
            <label className="block text-xs text-slate-600 dark:text-slate-400 font-medium mb-1">New Password</label>
            <div className="relative">
              <input
                type={showNewPw ? 'text' : 'password'}
                value={newPw}
                onChange={(e) => setNewPw(e.target.value)}
                placeholder={passwordHint}
                className={`${inputCls} pr-10`}
              />
              <button
                type="button"
                onClick={() => setShowNewPw((v) => !v)}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 transition-colors"
                aria-label={showNewPw ? 'Hide new password' : 'Show new password'}
              >
                {showNewPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>
          </div>

          {/* Confirm Password */}
          <div>
            <label className="block text-xs text-slate-600 dark:text-slate-400 font-medium mb-1">Confirm New Password</label>
            <div className="relative">
              <input
                type={showConfirmPw ? 'text' : 'password'}
                value={confirmPw}
                onChange={(e) => setConfirmPw(e.target.value)}
                placeholder="Repeat new password"
                className={`${inputCls} pr-10`}
              />
              <button
                type="button"
                onClick={() => setShowConfirmPw((v) => !v)}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 transition-colors"
                aria-label={showConfirmPw ? 'Hide confirm password' : 'Show confirm password'}
              >
                {showConfirmPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>
          </div>

          <StatusLine status={pwStatus} msg={pwMsg} />

          <button
            onClick={handleChangePassword}
            disabled={pwStatus === 'saving'}
            className="px-5 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-500 disabled:opacity-40 disabled:cursor-not-allowed text-white text-xs font-semibold transition-all"
          >
            {pwStatus === 'saving' ? 'Changing…' : 'Change Password'}
          </button>
        </div>
      </div>

      {/* ── Danger Zone ───────────────────────────────────── */}
      <div className="glass-panel p-6 rounded-2xl border border-red-500/20 space-y-4">
        <h3 className="font-bold text-red-600 dark:text-red-400 text-base flex items-center gap-2">
          <AlertTriangle className="w-4 h-4" />
          Danger Zone
        </h3>

        <div className="space-y-2">
          <p className="text-xs text-slate-600 dark:text-slate-400">
            Permanently delete all your chat history. This action cannot be undone.
          </p>

          {confirmClear && (
            <p className="text-xs text-amber-600 dark:text-amber-400 font-medium">
              Are you sure? Click again to confirm and clear everything.
            </p>
          )}

          <StatusLine status={clearStatus} msg={clearMsg} />

          <button
            onClick={handleClearAll}
            disabled={clearStatus === 'clearing'}
            className={`px-5 py-2 rounded-xl text-xs font-semibold transition-all border ${
              confirmClear
                ? 'bg-red-600 hover:bg-red-500 text-white border-red-500'
                : 'bg-red-500/10 hover:bg-red-500/20 text-red-600 dark:text-red-400 border-red-500/20'
            } disabled:opacity-40 disabled:cursor-not-allowed`}
          >
            {clearStatus === 'clearing'
              ? 'Clearing…'
              : confirmClear
              ? '⚠ Confirm — Clear All History'
              : 'Clear All Chat History'}
          </button>

          {confirmClear && (
            <button
              onClick={() => setConfirmClear(false)}
              className="ml-3 text-xs text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200 underline underline-offset-2 transition-colors"
            >
              Cancel
            </button>
          )}
        </div>
      </div>

      {/* ── Sign Out ──────────────────────────────────────── */}
      <div className="pt-1">
        <button
          onClick={logout}
          className="px-6 py-3 rounded-xl bg-white dark:bg-white/5 hover:bg-slate-100 dark:hover:bg-white/10 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-white/10 font-medium text-xs flex items-center gap-2 transition-all"
        >
          <LogOut className="w-4 h-4" />
          Sign Out of Account
        </button>
      </div>
    </div>
  );
};
