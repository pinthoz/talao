// localStorage, wrapped: it can be missing or full (private windows, quotas).
export const PREFS_KEY = "talao.prefs.v1";
export const ARCHIVE_KEY = "talao.archive.v1";
export const ARCHIVE_SIZE = 24;

export function load<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

export function save(key: string, value: unknown): boolean {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

export function remove(key: string): void {
  try { localStorage.removeItem(key); } catch { /* ignore */ }
}
