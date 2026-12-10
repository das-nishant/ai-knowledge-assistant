import { create } from 'zustand';

export type Theme = 'light' | 'dark';

interface ThemeState {
  theme: Theme;
  setTheme: (theme: Theme) => void;
  toggleTheme: () => void;
}

const STORAGE_KEY = 'theme';

function getInitialTheme(): Theme {
  if (typeof window === 'undefined') return 'dark';
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === 'light' || saved === 'dark') return saved;
  } catch {
    // Ignore storage access restrictions
  }
  return 'dark';
}

function applyTheme(theme: Theme, disableTransitions = false) {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  let styleGuard: HTMLStyleElement | null = null;

  // Suppress mismatched CSS transitions across gradients/backdrop-blur during theme flip
  if (disableTransitions) {
    styleGuard = document.createElement('style');
    styleGuard.appendChild(
      document.createTextNode('*, *::before, *::after { transition: none !important; }')
    );
    document.head.appendChild(styleGuard);
  }

  root.classList.toggle('dark', theme === 'dark');
  root.style.colorScheme = theme;

  try {
    localStorage.setItem(STORAGE_KEY, theme);
  } catch {
    // Ignore storage access restrictions
  }

  if (styleGuard) {
    void window.getComputedStyle(styleGuard).opacity;
    requestAnimationFrame(() => {
      styleGuard?.remove();
    });
  }
}

const initialTheme = getInitialTheme();
applyTheme(initialTheme);

export const useThemeStore = create<ThemeState>((set, get) => ({
  theme: initialTheme,

  setTheme: (theme: Theme) => {
    if (get().theme === theme) return;
    applyTheme(theme, true);
    set({ theme });
  },

  toggleTheme: () => {
    const next: Theme = get().theme === 'dark' ? 'light' : 'dark';
    applyTheme(next, true);
    set({ theme: next });
  },
}));
