import { authStorage } from '../services/authStorage';
import { isAxiosError } from 'axios';
import { endSession, sessionSignal } from '../services/session';
import { create } from 'zustand';
import { User } from '../types';
import { authService } from '../services/auth';
import { useChatStore } from './chatStore';
import { useDocumentStore } from './documentStore';

interface AuthState {
  user: User | null;
  sessionId: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  profileCheck: 'pending' | 'failed' | 'ready';
  login: (sessionId: string, user: User) => void;
  logout: () => void;
  updateUser: (user: User) => void;
  checkAuth: () => Promise<void>;
}

const parseStoredUser = (): User | null => {
  const raw = authStorage.getItem('user');
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    authStorage.removeItem('user');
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
  authStorage.removeItem('sessionId');
  authStorage.removeItem('user');
};

// Discard legacy bearer credentials instead of copying them into a new session.
if (authStorage.getItem('token') !== null) {
  authStorage.removeItem('token');
  authStorage.removeItem('user');
}
const savedSessionId = authStorage.getItem('sessionId');
let userRevision = 0;

export const useAuthStore = create<AuthState>((set, get) => ({
  user: parseStoredUser(),
  sessionId: savedSessionId || null,
  isAuthenticated: !!savedSessionId,
  isLoading: false,
  profileCheck: savedSessionId ? 'pending' : 'ready',

  login: (sessionId: string, user: User) => {
    userRevision++;
    if (get().user?.id !== user.id) clearView();
    authStorage.setItem('sessionId', sessionId);
    authStorage.setItem('user', JSON.stringify(user));
    set({ sessionId, user, isAuthenticated: true, isLoading: false, profileCheck: 'ready' });
  },

  updateUser: (user: User) => {
    userRevision++;
    authStorage.setItem('user', JSON.stringify(user));
    set({ user });
  },

  logout: async () => {
    const previous = get().sessionId;
    try {
      await authService.logout();
    } catch {
      // Offline logout must still discard the header required by the cookie.
    }
    if (get().sessionId !== previous || authStorage.getItem('sessionId') !== previous) return;
    userRevision++;
    clearSessionCaches();
    set({ sessionId: null, user: null, isAuthenticated: false, isLoading: false, profileCheck: 'ready' });
  },

  checkAuth: async () => {
    const sessionId = authStorage.getItem('sessionId');
    if (!sessionId) {
      set({ isAuthenticated: false, user: null, sessionId: null, isLoading: false, profileCheck: 'ready' });
      return;
    }
    if (get().isLoading) return;
    const signal = sessionSignal();
    const requestRev = userRevision;
    set({ isLoading: true, profileCheck: 'pending' });
    try {
      const user = await authService.getMe();
      if (signal.aborted || authStorage.getItem('sessionId') !== sessionId) return;
      if (requestRev !== userRevision) {
        set({ isLoading: false, profileCheck: 'ready' });
        return;
      }
      authStorage.setItem('user', JSON.stringify(user));
      set({ user, isAuthenticated: true, isLoading: false, profileCheck: 'ready' });
    } catch (error) {
      // The 401 interceptor may already have removed this sessionId.
      const active = authStorage.getItem('sessionId');
      if (signal.aborted || get().sessionId !== sessionId || (active !== null && active !== sessionId)) return;
      if (active === sessionId && !(isAxiosError(error) && error.response?.status === 401)) {
        set({ isLoading: false, profileCheck: 'failed' });
        return;
      }
      clearSessionCaches();
      set({ sessionId: null, user: null, isAuthenticated: false, isLoading: false, profileCheck: 'ready' });
    }
  },
}));
