import { isAxiosError } from 'axios';
import { endSession, sessionSignal } from '../services/session';
import { create } from 'zustand';
import { User } from '../types';
import { authService } from '../services/auth';
import { useChatStore } from './chatStore';
import { useDocumentStore } from './documentStore';

interface AuthState {
  user: User | null;
  token: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  profileCheck: 'pending' | 'failed' | 'ready';
  login: (token: string, user: User) => void;
  logout: () => void;
  updateUser: (user: User) => void;
  checkAuth: () => Promise<void>;
}

const parseStoredUser = (): User | null => {
  const raw = localStorage.getItem('user');
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    localStorage.removeItem('user');
    return null;
  }
};

const clearView = () => {
  endSession();
  useChatStore.getState().clearAllConversations();
  useChatStore.getState().setSelectedDocumentId(null);
  useChatStore.getState().setSelectedFolder(null);
  useDocumentStore.getState().reset();
};

const clearSessionCaches = () => {
  clearView();
  localStorage.removeItem('token');
  localStorage.removeItem('user');
};

const savedToken = localStorage.getItem('token');
let userRevision = 0;

export const useAuthStore = create<AuthState>((set, get) => ({
  user: parseStoredUser(),
  token: savedToken || null,
  isAuthenticated: !!savedToken,
  isLoading: false,
  profileCheck: savedToken ? 'pending' : 'ready',

  login: (token: string, user: User) => {
    userRevision++;
    if (get().user?.id !== user.id) clearView();
    localStorage.setItem('token', token);
    localStorage.setItem('user', JSON.stringify(user));
    set({ token, user, isAuthenticated: true, isLoading: false, profileCheck: 'ready' });
  },

  updateUser: (user: User) => {
    userRevision++;
    localStorage.setItem('user', JSON.stringify(user));
    set({ user });
  },

  logout: () => {
    userRevision++;
    clearSessionCaches();
    set({ token: null, user: null, isAuthenticated: false, isLoading: false, profileCheck: 'ready' });
  },

  checkAuth: async () => {
    const token = localStorage.getItem('token');
    if (!token) {
      set({ isAuthenticated: false, user: null, token: null, isLoading: false, profileCheck: 'ready' });
      return;
    }
    if (get().isLoading) return;
    const signal = sessionSignal();
    const requestRev = userRevision;
    set({ isLoading: true, profileCheck: 'pending' });
    try {
      const user = await authService.getMe();
      if (signal.aborted || localStorage.getItem('token') !== token) return;
      if (requestRev !== userRevision) {
        set({ isLoading: false, profileCheck: 'ready' });
        return;
      }
      localStorage.setItem('user', JSON.stringify(user));
      set({ user, isAuthenticated: true, isLoading: false, profileCheck: 'ready' });
    } catch (error) {
      // The 401 interceptor may already have removed this token.
      const active = localStorage.getItem('token');
      if (signal.aborted || get().token !== token || (active !== null && active !== token)) return;
      if (active === token && !(isAxiosError(error) && error.response?.status === 401)) {
        set({ isLoading: false, profileCheck: 'failed' });
        return;
      }
      clearSessionCaches();
      set({ token: null, user: null, isAuthenticated: false, isLoading: false, profileCheck: 'ready' });
    }
  },
}));
