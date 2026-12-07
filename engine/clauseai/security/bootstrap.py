"""First-admin bootstrap token.

A fresh installation has no accounts, so there is nothing to log in as. Instead
of allowing any loopback visitor to claim the admin role, the server writes a
single high-entropy token to ``data/bootstrap.token`` (mode ``0600``) and
accepts it exactly once, while the ``users`` table is still empty.

The token is deliberately stored in clear text: it must be readable by the
operator from the console or the file system on a machine they already control,
and it is deleted as soon as the first account exists. Comparison uses
:func:`hmac.compare_digest`, and consumption renames the file before unlinking
it so two concurrent registrations cannot both win.
"""

from __future__ import annotations

import hmac
import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from ..config import ResolvedPaths

BOOTSTRAP_FILENAME = "bootstrap.token"
TOKEN_BYTES = 32
TOKEN_GROUPS = 4

__all__ = [
    "BOOTSTRAP_FILENAME",
    "BootstrapToken",
    "bootstrap_token_path",
    "consume_bootstrap_token",
    "ensure_bootstrap_token",
    "format_token",
    "read_bootstrap_token",
    "verify_bootstrap_token",
]


@dataclass(frozen=True, slots=True)
class BootstrapToken:
    """A bootstrap token and whether this call created it."""

    path: Path
    token: str
    created: bool


def bootstrap_token_path(paths: ResolvedPaths) -> Path:
    """Return the token location inside the installation's data directory."""
    return paths.data_dir / BOOTSTRAP_FILENAME


def format_token(raw: bytes) -> str:
    """Group a raw token into dash-separated hex so it is readable aloud."""
    digest = raw.hex()
    size = len(digest) // TOKEN_GROUPS
    return "-".join(digest[index : index + size] for index in range(0, len(digest), size))


def _normalise(token: str) -> str:
    return token.strip().lower()


def read_bootstrap_token(paths: ResolvedPaths) -> str | None:
    """Read the token if it exists; ``None`` when there is no token file."""
    path = bootstrap_token_path(paths)
    try:
        text = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except OSError:
        return None
    return text or None


def ensure_bootstrap_token(paths: ResolvedPaths) -> BootstrapToken | None:
    """Create ``data/bootstrap.token`` (0600) when absent.

    Returns the token only when this call created it, so callers can print it
    once. Returns ``None`` when a token is already present, which keeps server
    restarts from rotating the value the operator was told about.
    """
    path = bootstrap_token_path(paths)
    existing = read_bootstrap_token(paths)
    if existing is not None:
        return None

    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    token = format_token(secrets.token_bytes(TOKEN_BYTES))
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    try:
        descriptor = os.open(path, flags, 0o600)
    except FileExistsError:
        # Another process created it between the read and the open.
        return None
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(token + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(path, 0o600)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return BootstrapToken(path=path, token=token, created=True)


def verify_bootstrap_token(paths: ResolvedPaths, supplied: str | None) -> bool:
    """Constant-time check of a supplied token against the stored one."""
    if not supplied:
        return False
    expected = read_bootstrap_token(paths)
    if not expected:
        return False
    return hmac.compare_digest(_normalise(expected), _normalise(supplied))


def consume_bootstrap_token(paths: ResolvedPaths) -> bool:
    """Delete the token, returning ``True`` for the caller that removed it.

    ``os.replace`` is atomic, so when two registrations race only one moves the
    file and the other sees ``FileNotFoundError``.
    """
    path = bootstrap_token_path(paths)
    trash = path.with_name(f"{path.name}.used.{os.getpid()}")
    try:
        os.replace(path, trash)
    except FileNotFoundError:
        return False
    except OSError:
        return False
    trash.unlink(missing_ok=True)
    return True
