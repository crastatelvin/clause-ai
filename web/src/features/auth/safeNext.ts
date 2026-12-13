/**
 * Validate a `next` destination.
 *
 * Only same-origin absolute paths are allowed. Rejecting scheme-relative
 * (`//host`) and backslash tricks prevents an open redirect after login.
 */
export function safeNext(raw: string | null | undefined): string {
  if (!raw) return '/library';
  if (!raw.startsWith('/')) return '/library';
  if (raw.startsWith('//') || raw.startsWith('/\\')) return '/library';
  // Control characters can be used to smuggle a new origin past a naive check.
  if (/[\\\u0000-\u001f]/.test(raw)) return '/library';
  return raw;
}

/** Build a login URL that returns to `location` after a successful sign-in. */
export function loginPathFor(location: { pathname: string; search: string }): string {
  const next = `${location.pathname}${location.search}`;
  if (next === '/' || next.startsWith('/login')) return '/login';
  return `/login?next=${encodeURIComponent(next)}`;
}
