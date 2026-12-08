# Authentication & Accounts — Full End-to-End Design

> Complete local account system: registration, login, sessions, CSRF, password
> recovery, roles, profile, API tokens, lockout, audit, and the matching UI.
> No cloud identity provider, no email requirement, no external service.

---

## 1. Access modes

| Mode | Bind | Auth required | Registration | Use |
|---|---|---|---|---|
| `loopback` | `127.0.0.1` | no (opt-in) | disabled | single user, default |
| `local` | `127.0.0.1` | yes | invite / bootstrap | shared machine, several people |
| `lan` | `0.0.0.0` + TLS | yes | invite only | trusted LAN, small team |

`access.mode` is stored in `config/local.yaml`, `data/onboarding.json`, and the
`settings` table. The server refuses to start in `lan` mode without:

- at least one `admin` user,
- `CLAUSE_TLS_CERT` and `CLAUSE_TLS_KEY` (or a reverse proxy asserted via
  `CLAUSE_TRUST_PROXY=1`),
- `CLAUSE_ALLOWED_HOSTS` set (Host header allowlist).

`loopback` mode still ships the full auth stack; it is simply not enforced.
Turning on `auth.required=true` in loopback gives a local login with no LAN
exposure.

---

## 2. Account lifecycle

```
        ┌──────────────┐   bootstrap token    ┌──────────┐
        │  no users    │ ───────────────────► │  admin   │
        └──────────────┘                      └────┬─────┘
                                                   │ invite / admin create
                                      ┌────────────▼────────────┐
                                      │ analyst / viewer users  │
                                      └────────────┬────────────┘
                                                   │ delete / disable
                                      ┌────────────▼────────────┐
                                      │ soft-deleted, anonymized│
                                      └─────────────────────────┘
```

### 2.1 First admin (bootstrap)

On first start with zero users:

1. Generate a 32-byte token, write `data/bootstrap.token` with mode `0600`.
2. Print it once to the console and show it in web onboarding step 6:
   `Bootstrap token: 7f3c-...-9a21` (also `GET /api/v1/auth/bootstrap-status`
   returns `{required:true}` — never the token over the network).
3. `POST /api/v1/auth/register` with `{bootstrap_token, username, password, ...}`
   creates the first user with `role=admin`.
4. Delete `data/bootstrap.token` atomically on success.
5. Further registrations follow `registration_policy`.

The bootstrap token is only accepted while `users == 0`. It is compared in
constant time and rate-limited to 5 attempts/minute/IP.

### 2.2 Registration policy

| Policy | Behavior |
|---|---|
| `bootstrap` | only the first admin can register |
| `invite` (default) | registration requires a valid invite code |
| `open` | anyone who can reach the UI can register (warned; LAN only) |
| `closed` | admins create users from Settings |

Invites: `POST /api/v1/auth/invites` (admin) → `{code, role, expires_at,
max_uses}`. Code format `inv_<24 base62>`, stored as SHA-256, single-use by
default, default expiry 72 h.

### 2.3 User fields

```python
class UserCreate(BaseModel):
    username: str          # 3–32, ^[a-z0-9][a-z0-9_.-]*$, lowercase-normalized
    email: EmailStr | None = None
    display_name: str      # 1–64
    password: str          # 12–128
    bootstrap_token: str | None = None
    invite_code: str | None = None
    accept_disclaimer: bool
```

Validation rules:

- Username: lowercase, unique case-insensitively; reserved names rejected
  (`admin`, `root`, `system`, `clauseai`, `api`, `support`, `null`, `undefined`).
- Email: optional; if present, unique case-insensitively; never verified by
  email in v1 (no SMTP); used for login and display only.
- Display name: trimmed, control characters stripped, HTML escaped on render.
- Password: 12–128 chars; must not contain username/email local-part; checked
  against a bundled common-password list (top 10k, offline); zxcvbn-style score
  ≥ 3; rejected if equal to the previous password.
- `accept_disclaimer` must be true; the disclaimer text is versioned and the
  accepted version is stored.

### 2.4 Account states

`active` → `disabled` (admin action, sessions revoked) → `deleted` (soft delete,
profile fields anonymized immediately; the opaque user id keeps analyses and
audit events attributable). Login is refused for `disabled` and `deleted` with
the same generic error as a bad password.

---

## 3. Passwords

- **Hash:** Argon2id, `time_cost=3`, `memory_cost=65536` (64 MiB),
  `parallelism=2`, `hash_len=32`, `salt_len=16`. Parameters stored in the hash
  string (`$argon2id$v=19$m=65536,t=3,p=2$...`), so they can be raised later.
- **Pepper (optional):** `CLAUSE_PASSWORD_PEPPER` mixed in before hashing; if
  set, rotating it requires a rehash-on-login migration. Off by default.
- **Rehash on login** when parameters are below current policy.
- **Password history:** last 5 hashes in `password_history`; reuse rejected.
- **Comparison:** `argon2.verify` only; never `==`.
- **No password in logs, audit meta, or error messages.**
- **Change password** requires the current password, revokes all other
  sessions, and rotates the CSRF token.

### Password strength meter

Client-side estimate (length, character classes, common-pattern penalty,
dictionary check against the same bundled list via a small shipped wordlist
hash set). The server re-validates; the client meter is advisory only.

---

## 4. Sessions

| Property | Value |
|---|---|
| Token | 32 random bytes, base64url (`secrets.token_urlsafe(32)`) |
| Cookie | `clause_session` |
| Storage | SHA-256 of token in `sessions.token_hash` (unique) |
| Flags | `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` when TLS |
| Idle timeout | 12 hours (sliding, `last_seen_at` updated at most once/min) |
| Absolute timeout | 7 days (30 days with “remember me”) |
| Rotation | on login, password change, role change, privilege elevation |
| Revocation | logout, admin action, password reset, “sign out everywhere” |

- Session fixation is prevented by always issuing a new token at login.
- `GET /auth/me` returns the user and session metadata; expired or revoked
  cookies return `401 AUTH_REQUIRED`.
- Expired rows stay in the table but are rejected at authentication time; the
  account page only lists live sessions. A periodic purge is a deployment
  maintenance task, not an authentication dependency.
- Concurrent sessions are allowed and listed in Account → Security, each with
  IP, user agent, created/last-seen, and a revoke button.

---

## 5. CSRF

Double-submit with a signed token:

1. On any `GET`, if no `clause_csrf` cookie exists, set one:
   `base64url(32 random bytes)`, **not** HttpOnly, `SameSite=Lax`, `Path=/`.
2. Mutating requests (`POST/PUT/PATCH/DELETE`) must send
   `X-CSRF-Token` equal to the cookie value. This covers every mutating route,
   including settings, rule packs, onboarding, data, users, and account
   management.
3. The server compares in constant time and also checks `Origin`/`Referer`
   against `CLAUSE_ALLOWED_ORIGINS` when present.
4. Login and registration require CSRF too (the cookie is issued by the login
   page’s `GET /auth/csrf`).
5. On login and password change, rotate the CSRF cookie.
6. API-token requests are exempt (they carry no ambient cookie) but still
   require `Authorization: Bearer`.

`loopback` mode is the documented exception: a single-user install with no
account has no ambient credential to protect, so browser mutations are accepted
without the token until the mode changes to `local` or `lan`. Login,
registration, and data reset still require it in every mode.

Failure: `403 AUTH_CSRF`.

---

## 6. Login, lockout, and rate limits

- Identifier: username **or** email, case-insensitive.
- Error is always `AUTH_INVALID_CREDENTIALS` (“Invalid username or password”),
  whether the user exists or not.
- When the user does not exist, still run a dummy Argon2 verify against a fixed
  hash to equalize timing.
- Per-IP: 10 login attempts/minute, burst 5.
- Per-account: 10 failures per 15 minutes → locked 15 minutes, doubling to a
  cap of 24 hours; successful login clears the counter.
- `429 AUTH_RATE_LIMITED` with `Retry-After`; the UI shows a countdown.
- Registration: 3/hour/IP. Password recovery: 5/hour/IP and per user.
- Failed attempts are audited with IP and user agent (never the password).
- Optional TOTP is P1 (schema reserves `totp_secret`, `totp_enabled`).

---

## 7. Password recovery (no email required)

At registration the user receives **10 one-time recovery codes**
(`XXXX-XXXX-XXXX`, Crockford base32), shown once and downloadable as
`clauseai-recovery-<username>.txt`. Only Argon2id hashes are stored.

Flow:

1. `/forgot-password` → enter username or email.
2. Always respond “If the account exists, recovery instructions are available.”
3. If the account exists and has unused codes, the next screen asks for one
   recovery code + new password (the code is verified server-side).
4. On success: consume the code, revoke all sessions, invalidate remaining
   codes? **No** — keep the remaining 9 valid (documented), rotate CSRF, and
   require login.
5. Admin can also reset any user’s password from Settings → Users (generates a
   one-time temporary password). The account is marked
   `must_change_password`; until it changes the password, every route except
   `GET /auth/me`, `POST /auth/password`, and logout returns
   `403 PASSWORD_CHANGE_REQUIRED`.

SMTP is not implemented in v1. Password recovery uses the one-time codes above,
and the authentication flow makes no outbound network calls.

---

## 8. Roles and permissions

| Capability | admin | analyst | viewer |
|---|:--:|:--:|:--:|
| View own analyses | ✓ | ✓ | ✓ |
| View all analyses | ✓ | – | – |
| Upload / analyze | ✓ | ✓ | – |
| Chat / export | ✓ | ✓ | ✓ (read-only export) |
| Delete own analysis | ✓ | ✓ | – |
| Delete any analysis | ✓ | – | – |
| Manage users / invites | ✓ | – | – |
| Change settings / providers | ✓ | – | – |
| Manage rule packs | ✓ | – | – |
| View audit log | ✓ | – | – |
| Create API tokens | ✓ | ✓ | ✓ (read/export scope) |

- Ownership is `user_id` on documents, analyses, chat threads.
- Admins bypass ownership checks.
- The last active admin cannot be deleted, disabled, or demoted
  (`409 AUTH_LAST_ADMIN`).
- Permission checks live in `security/permissions.py` and are enforced in the
  service layer, not only the router.

---

## 9. Profile and account management

`/account` with three tabs:

| Tab | Contents |
|---|---|
| Profile | display name, email, avatar initials, timezone, language, member since |
| Security | change password, recovery codes (regenerate, download), active sessions (revoke), sign out everywhere |
| API tokens | create (name, scopes, expiry), copy once, list with last used, revoke |

Account actions:

- **Update profile** — `PATCH /auth/me`; email uniqueness re-checked.
- **Change password** — `POST /auth/password`; requires current password.
- **Regenerate recovery codes** — requires password; invalidates old codes.
- **Revoke session** — `DELETE /auth/sessions/{id}`.
- **Delete account** — requires password + typed username; soft-deletes, revokes
  sessions/tokens, and anonymizes the profile immediately while preserving the
  opaque user id for audit attribution; last admin blocked.

---

## 10. API tokens

- Format: `clause_pat_` + 32 random bytes, base64url (prefix helps scanners).
- Stored: SHA-256 only; the plaintext is shown once.
- Fields: `name`, at least one scope from `read, write, export, chat, admin`,
  `expires_at` (default 90 days, max 365), `last_used_at`.
- Header: `Authorization: Bearer clause_pat_...`.
- Tokens are user-scoped and subject to the same permission matrix. A token can
  never exceed its owner’s role, and administrative routes additionally require
  the `admin` scope: a read-only token owned by an admin is still refused.
- Only a `write` or `admin` token may create another token, and the child
  scopes must be a subset of the caller’s scopes (an `admin` token may grant
  anything). A read-only token cannot mint an elevated credential.
- Revocation is immediate; a revoked or expired token returns `401
  AUTH_REQUIRED`.
- Rate limit: 60 requests/minute/token by default.

---

## 11. Database schema (auth portion)

```sql
CREATE TABLE users (
  id TEXT PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,          -- stored lowercase
  email TEXT UNIQUE,                      -- stored lowercase, nullable
  display_name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  password_changed_at TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'analyst',   -- admin | analyst | viewer
  status TEXT NOT NULL DEFAULT 'active',  -- active | disabled | deleted
  must_change_password INTEGER NOT NULL DEFAULT 0,
  totp_secret TEXT,
  totp_enabled INTEGER NOT NULL DEFAULT 0,
  disclaimer_version TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  deleted_at TEXT
);

CREATE TABLE password_history (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL, password_hash TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE recovery_codes (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL, code_hash TEXT NOT NULL,
  used_at TEXT, created_at TEXT NOT NULL
);

CREATE TABLE sessions (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE, csrf_hash TEXT,
  ip TEXT, user_agent TEXT,
  created_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
  expires_at TEXT NOT NULL, revoked_at TEXT
);

CREATE TABLE login_attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  identifier TEXT, ip TEXT, user_id TEXT, success INTEGER NOT NULL,
  reason TEXT, created_at TEXT NOT NULL
);

CREATE TABLE invites (
  id TEXT PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE,
  role TEXT NOT NULL, created_by TEXT,
  max_uses INTEGER NOT NULL DEFAULT 1, uses INTEGER NOT NULL DEFAULT 0,
  expires_at TEXT, created_at TEXT NOT NULL, revoked_at TEXT
);

CREATE TABLE api_tokens (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL, name TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE, scopes TEXT NOT NULL,
  last_used_at TEXT, expires_at TEXT, revoked_at TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE user_settings (
  user_id TEXT PRIMARY KEY, settings_json TEXT NOT NULL, updated_at TEXT NOT NULL
);
```

Indexes: `users(username)`, `users(email)`, `sessions(user_id, expires_at)`,
`login_attempts(identifier, created_at)`, `login_attempts(ip, created_at)`,
`api_tokens(user_id)`.

Migrations are append-only; the auth tables ship in the initial M2 migration.

---

## 12. API endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/auth/csrf` | public | issue/refresh CSRF cookie |
| GET | `/auth/bootstrap-status` | public | `{required: bool}` |
| POST | `/auth/register` | public* | create account (bootstrap/invite/open) |
| POST | `/auth/login` | public | create session |
| POST | `/auth/logout` | session | revoke current session |
| GET | `/auth/me` | session/token | current user + session |
| PATCH | `/auth/me` | session | update profile |
| POST | `/auth/password` | session | change password |
| POST | `/auth/password/forgot` | public | begin recovery (generic reply) |
| POST | `/auth/password/reset` | public | reset with recovery code |
| POST | `/auth/recovery-codes` | session | regenerate codes |
| GET | `/auth/sessions` | session | list active sessions |
| DELETE | `/auth/sessions/{id}` | session | revoke one session |
| POST | `/auth/sessions/revoke-all` | session | sign out everywhere |
| DELETE | `/auth/me` | session | delete account |
| GET | `/auth/tokens` | session | list API tokens |
| POST | `/auth/tokens` | session | create token (plaintext once) |
| DELETE | `/auth/tokens/{id}` | session | revoke token |
| GET | `/auth/invites` | admin | list invites |
| POST | `/auth/invites` | admin | create invite |
| DELETE | `/auth/invites/{id}` | admin | revoke invite |
| GET | `/auth/users` | admin | list users |
| POST | `/auth/users` | admin | create user |
| PATCH | `/auth/users/{id}` | admin | role/status/display name |
| POST | `/auth/users/{id}/reset-password` | admin | temporary password |
| DELETE | `/auth/users/{id}` | admin | soft delete |

\* registration is gated by `registration_policy` and the first-admin rule.

### Error codes

`AUTH_REQUIRED`, `AUTH_INVALID_CREDENTIALS`, `AUTH_RATE_LIMITED`,
`PASSWORD_CHANGE_REQUIRED`, `AUTH_CSRF`, `FORBIDDEN`, `VALIDATION_ERROR`,
`AUTH_USERNAME_TAKEN`, `AUTH_EMAIL_TAKEN`, `AUTH_INVITE_INVALID`,
`AUTH_BOOTSTRAP_INVALID`, `AUTH_REGISTRATION_CLOSED`,
`AUTH_RECOVERY_CODE_INVALID`, `AUTH_LAST_ADMIN`, `NOT_FOUND`.

All map to the standard `{error:{code,message,details,request_id}}` envelope.

### Login response

```json
{
  "user": {
    "id": "usr_...", "username": "devi", "display_name": "Devi",
    "email": null, "role": "admin", "must_change_password": false
  },
  "session": {
    "expires_at": "2026-12-10T10:00:00Z",
    "absolute_expires_at": "2026-12-10T10:00:00Z"
  }
}
```

`Set-Cookie: clause_session=...; HttpOnly; SameSite=Lax; Path=/; Max-Age=...`
`Set-Cookie: clause_csrf=...; SameSite=Lax; Path=/`

---

## 13. Frontend

### Routes

```
/login               → email-or-username + password, remember me, links
/register            → bootstrap token or invite code, full validation
/first-run           → shown when users == 0; creates the admin
/forgot-password     → identifier, generic reply
/reset-password      → recovery code + new password
/account             → Profile | Security | API tokens
/account/sessions    → active sessions
```

### Guards

```
<RequireAuth>        → redirect /login?next=<path> when 401
<RequireAdmin>       → 403 page for non-admins
<RedirectIfAuthed>   → /library when already logged in
<RequireOnboarding>  → /onboarding when onboarding incomplete
```

- `next` is validated to a same-origin relative path (no open redirect).
- A global 401 handler clears the query cache and redirects once.
- Session expiry shows a toast and preserves the current route for re-login.

### Login page

- One identifier field (username or email), password with show/hide.
- “Remember me” (30-day absolute session).
- “Forgot password?” and “Create account” links when policy allows.
- Inline error, `aria-live`, disabled submit while pending, Enter submits.
- Caps-lock hint; `autocomplete="username"` / `"current-password"`; password
  manager friendly.
- After login: `next` → `/onboarding` if incomplete → `/library`.

### Register page

- Username, display name, email (optional), password, confirm.
- Strength meter + requirement checklist (length, no username, not common).
- Bootstrap token field only when `bootstrap-status.required` is true.
- Invite code field when policy is `invite` (prefilled from `?invite=`).
- Disclaimer checkbox with versioned text and link.
- On success: show recovery codes once, require “I saved these codes”, then log
  in automatically.

### First-run page

Explains that this instance has no accounts, shows the bootstrap token location
(console / `data/bootstrap.token`), and creates the admin. If onboarding is also
incomplete, `/first-run` runs before `/onboarding`.

### Account page

- Profile form with optimistic save and toast.
- Security: change password, recovery-code status (remaining count, regenerate),
  sessions table with revoke, sign out everywhere.
- API tokens: create dialog (name, scopes, expiry), copy-once banner, revoke.
- Delete account: danger zone with typed confirmation.

### UX rules

- Never reveal whether a username/email exists.
- Show lockout countdown, not a raw 429.
- Keep the form state on validation errors; never clear the password field on a
  server error (only on success).
- All auth pages work at 360 px, keyboard-only, and with a screen reader.
- No external assets, no analytics, no third-party captcha.

---

## 14. Audit events

Every auth action writes `audit_events` with `user_id`, `action`, `ip`,
`user_agent` (truncated), `request_id`, and non-sensitive metadata:

`auth.bootstrap`, `auth.register`, `auth.login.ok`, `auth.login.fail`,
`auth.logout`, `auth.password.change`, `auth.password.reset`,
`auth.recovery.regenerate`, `auth.session.revoke`, `auth.token.create`,
`auth.token.revoke`, `auth.invite.create`, `auth.user.disable`,
`auth.user.delete`, `auth.role.change`.

Never log passwords, tokens, recovery codes, or cookie values.

---

## 15. Security checklist

- [ ] Argon2id parameters at or above OWASP 2024 guidance.
- [ ] Generic auth errors; dummy verify for unknown users.
- [ ] Constant-time comparisons for tokens and CSRF.
- [ ] Session token 256-bit, stored hashed, rotated on login.
- [ ] Cookie flags correct; `Secure` under TLS; `SameSite=Lax`.
- [ ] CSRF on every mutation; Origin/Referer check.
- [ ] Rate limits and lockout with `Retry-After`.
- [ ] Open-redirect protection on `next`.
- [ ] Username/email uniqueness case-insensitive.
- [ ] Password history and common-password rejection.
- [ ] Last-admin protection.
- [ ] Disabled/deleted users cannot authenticate and lose sessions.
- [ ] Recovery codes single-use, hashed, rate-limited.
- [ ] API tokens hashed, scoped, expiring, revocable.
- [ ] Security headers: CSP, `X-Frame-Options: DENY`, `Referrer-Policy`,
      `X-Content-Type-Options`, HSTS when TLS.
- [ ] Auth pages not cached (`Cache-Control: no-store`).
- [ ] No credential material in logs, audit, or error envelopes.

---

## 16. Testing

| Layer | Tests |
|---|---|
| Unit | username/email normalization, password policy, hash/verify, token hashing, permission matrix |
| API | bootstrap once, register via invite, duplicate user, login ok/fail/locked, CSRF reject, session expiry, revoke-all, password change, recovery code, token CRUD, last-admin guard |
| DB | uniqueness constraints, cascade on delete, password history |
| UI | login/register validation, lockout countdown, recovery-code acknowledge, guarded routes, 401 redirect |
| E2E | first-run → register → login → upload → logout → login → change password → re-login with new password → delete account |
| Security | enumeration timing, open redirect, CSRF, session fixation, brute force, cookie flags |

Fast tests use a fixed Argon2 cost override (`CLAUSE_TEST_FAST_HASH=1`) so the
suite stays under a few seconds; one test asserts production parameters.

---

## 17. Acceptance criteria

- [ ] Fresh install with zero users offers first-admin creation and only one
      bootstrap succeeds; the token file is removed.
- [ ] Registration, login, logout, and guarded routes work end to end.
- [ ] Duplicate username/email and weak passwords are rejected with clear,
      non-enumerating errors.
- [ ] Sessions survive a server restart, expire on schedule, and can be revoked.
- [ ] CSRF blocks a mutation without the header and allows it with it.
- [ ] Lockout triggers after the configured failures and clears on success.
- [ ] Password change revokes other sessions; recovery code resets a password.
- [ ] Roles enforce the permission matrix server-side.
- [ ] API tokens authenticate CLI/MCP requests and can be revoked.
- [ ] Audit log records every auth action without secrets.
- [ ] `lan` mode refuses to start without TLS (or trusted proxy) and an admin.
- [ ] No auth flow makes an external network call (SMTP opt-in excepted).
