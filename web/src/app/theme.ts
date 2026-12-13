/**
 * Theme resolution and persistence.
 *
 * The pre-paint script in `index.html` already set `data-theme` on <html>, so
 * this module never decides the *initial* theme: it reads what is there and
 * keeps it in sync afterwards. Keeping both in step matters — a mismatch shows
 * up as a flash of the wrong palette on reload.
 */

export type Theme = 'light' | 'dark';

export const THEME_STORAGE_KEY = 'clauseai-theme';
export const THEME_ATTRIBUTE = 'data-theme';

function isTheme(value: string | null): value is Theme {
  return value === 'light' || value === 'dark';
}

/** The theme currently applied to the document, if it is a valid one. */
export function readAppliedTheme(): Theme {
  if (typeof document === 'undefined') return 'light';
  const applied = document.documentElement.getAttribute(THEME_ATTRIBUTE);
  return isTheme(applied) ? applied : 'light';
}

/** The stored preference, or null when the user has never chosen one. */
export function readStoredTheme(): Theme | null {
  if (typeof window === 'undefined') return null;
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    return isTheme(stored) ? stored : null;
  } catch {
    // Private mode, disabled storage, quota errors: fall back to no preference.
    return null;
  }
}

/** The theme the OS asks for. */
export function readPreferredTheme(): Theme {
  if (typeof window === 'undefined' || !window.matchMedia) return 'light';
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

/** Apply a theme to the document and persist it. */
export function applyTheme(theme: Theme): void {
  if (typeof document !== 'undefined') {
    document.documentElement.setAttribute(THEME_ATTRIBUTE, theme);
  }
  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // A failed write only costs the preference, never the current render.
    }
  }
}

export function nextTheme(theme: Theme): Theme {
  return theme === 'dark' ? 'light' : 'dark';
}
