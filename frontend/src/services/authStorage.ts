type AuthKey = 'sessionId' | 'user' | 'token';

// Only shadow failed writes. Normal reads must see changes made in other tabs.
const overrides = new Map<AuthKey, string | null>();

function write(key: AuthKey, value: string | null) {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
    overrides.delete(key);
  } catch {
    overrides.set(key, value);
    // A full quota can still allow removal of an older account's cached data.
    if (value !== null) {
      try { window.localStorage.removeItem(key); } catch { /* Storage is blocked. */ }
    }
  }
}

export const authStorage = {
  getItem(key: AuthKey) {
    if (overrides.has(key)) return overrides.get(key) ?? null;
    try {
      return window.localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  setItem: write,
  removeItem: (key: AuthKey) => write(key, null),
  sessionChanged(event: StorageEvent, current: string | null) {
    if (event.key !== 'sessionId' && event.key !== null) return false;
    try {
      return event.storageArea === window.localStorage &&
        window.localStorage.getItem('sessionId') !== current;
    } catch {
      return false;
    }
  },
};
