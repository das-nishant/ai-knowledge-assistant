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

const clearSessionCaches = () => {
  endSession();
  localStorage.removeItem('token');
  localStorage.removeItem('user');
  useChatStore.getState().clearAllConversations();
  useChatStore.getState().setSelectedDocumentId(null);
  useChatStore.getState().setSelectedFolder(null);
  useDocumentStore.getState().reset();
};

const savedToken = localStorage.getItem('token');
let userRevision = 0;

export const useAuthStore = create<AuthState>((set) => ({
  user: parseStoredUser(),
  token: savedToken || null,
  isAuthenticated: !!savedToken,
  isLoading: false,

  login: (token: string, user: User) => {
    userRevision++;
    localStorage.setItem('token', token);
    localStorage.setItem('user', JSON.stringify(user));
    set({ token, user, isAuthenticated: true });
  },

  updateUser: (user: User) => {
    userRevision++;
    localStorage.setItem('user', JSON.stringify(user));
    set({ user });
  },

  logout: () => {
    userRevision++;
    clearSessionCaches();
    set({ token: null, user: null, isAuthenticated: false, isLoading: false });
  },

  checkAuth: async () => {
    const token = localStorage.getItem('token');
    if (!token) {
      set({ isAuthenticated: false, user: null, token: null });
      return;
    }
    const signal = sessionSignal();
    const requestRev = userRevision;
    set({ isLoading: true });
    try {
      const user = await authService.getMe();
      if (signal.aborted) return;
      if (requestRev !== userRevision) {
        set({ isLoading: false });
        return;
      }
      localStorage.setItem('user', JSON.stringify(user));
      set({ user, isAuthenticated: true, isLoading: false });
    } catch {
      if (signal.aborted) return;
      clearSessionCaches();
      set({ token: null, user: null, isAuthenticated: false, isLoading: false });
    }
  },
}));
