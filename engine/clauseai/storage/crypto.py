"""Optional AES-256-GCM encryption for stored document blobs.

The key lives outside the database and blobs: a local file with mode ``0600``
(the default) or ``CLAUSE_BLOB_KEY`` for tests and managed deployments. The
envelope is ``CLB1 || nonce || ciphertext||tag``; the AES-GCM tag makes a wrong
key or a modified blob fail closed instead of returning garbage.

Encryption is opt-in. A store without a key keeps plaintext blobs and remains
compatible with one that has a key, which is what makes migration in place safe.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import cast

from ..config import Settings

MAGIC = b"CLB1"
KEY_BYTES = 32
NONCE_BYTES = 12
KEY_FILE_MODE = 0o600


class CryptoError(Exception):
    """The key is missing, wrong, or the envelope is malformed."""


class CryptoUnavailable(CryptoError):
    """The optional ``cryptography`` package is not installed."""


def _aesgcm() -> type:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise CryptoUnavailable(
            "blob encryption needs the 'crypto' extra: pip install -e 'engine[crypto]'"
        ) from exc
    return AESGCM


def load_or_create_key(path: Path) -> bytes:
    """Read a 32-byte key, creating it with mode 0600 when absent."""
    path = Path(path)
    if path.is_file():
        key = path.read_bytes()
        if len(key) != KEY_BYTES:
            raise CryptoError(f"blob key must be {KEY_BYTES} bytes, found {len(key)}")
        return key

    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = secrets.token_bytes(KEY_BYTES)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, KEY_FILE_MODE)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(key)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    path.chmod(KEY_FILE_MODE)
    return key


def key_from_env(value: str) -> bytes:
    """Decode ``CLAUSE_BLOB_KEY`` (hex or base64) and validate its length."""
    import base64
    import binascii

    raw: bytes
    try:
        raw = bytes.fromhex(value)
    except ValueError:
        try:
            raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        except (binascii.Error, ValueError) as exc:
            raise CryptoError("CLAUSE_BLOB_KEY is neither hex nor base64") from exc
    if len(raw) != KEY_BYTES:
        raise CryptoError(f"CLAUSE_BLOB_KEY must decode to {KEY_BYTES} bytes")
    return raw


def is_encrypted(data: bytes) -> bool:
    return data.startswith(MAGIC)


def encrypt(key: bytes, plaintext: bytes) -> bytes:
    aesgcm = _aesgcm()(key)
    nonce = secrets.token_bytes(NONCE_BYTES)
    return cast(bytes, MAGIC + nonce + aesgcm.encrypt(nonce, plaintext, MAGIC))


def decrypt(key: bytes, envelope: bytes) -> bytes:
    if not is_encrypted(envelope):
        raise CryptoError("blob is not encrypted")
    aesgcm = _aesgcm()(key)
    body = envelope[len(MAGIC) :]
    nonce, ciphertext = body[:NONCE_BYTES], body[NONCE_BYTES:]
    try:
        return cast(bytes, aesgcm.decrypt(nonce, ciphertext, MAGIC))
    except Exception as exc:  # noqa: BLE001 - vendor error type is an implementation detail
        raise CryptoError("blob could not be decrypted; wrong key or corrupt data") from exc


def migrate_blobs(root: Path | str, key: bytes) -> int:
    """Encrypt every plaintext blob under ``root`` in place; return the count."""
    root = Path(root)
    migrated = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or ".tmp" in path.parts:
            continue
        data = path.read_bytes()
        if is_encrypted(data):
            continue
        encrypted = encrypt(key, data)
        temporary = path.with_name(f".{path.name}.enc")
        temporary.write_bytes(encrypted)
        temporary.chmod(KEY_FILE_MODE)
        temporary.replace(path)
        migrated += 1
    return migrated


def blob_key_for(settings: Settings) -> bytes | None:
    """The configured blob key, or ``None`` when encryption is off."""
    storage = settings.app.storage
    if not storage.encrypt_at_rest:
        return None
    env = os.environ.get("CLAUSE_BLOB_KEY")
    if env:
        return key_from_env(env)
    return load_or_create_key(settings.paths.data_dir / storage.key_file)


__all__ = [
    "CryptoError",
    "CryptoUnavailable",
    "MAGIC",
    "blob_key_for",
    "decrypt",
    "encrypt",
    "is_encrypted",
    "key_from_env",
    "load_or_create_key",
    "migrate_blobs",
]
