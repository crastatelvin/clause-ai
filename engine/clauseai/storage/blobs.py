"""Content-addressed blob storage.

Bytes live at ``data/blobs/<aa>/<sha256>``. Writes are atomic (temp file, fsync,
rename) and deduplicated by content hash. Reads verify the hash, so a damaged
or tampered blob is reported instead of silently returning wrong bytes.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

from .crypto import CryptoError, decrypt, encrypt, is_encrypted

_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")


class BlobError(Exception):
    """Base class for blob storage failures."""


class BlobNotFound(BlobError):
    """The requested digest is not present in the store."""


class BlobCorrupt(BlobError):
    """The stored bytes do not match their digest."""


class BlobStore:
    def __init__(self, root: Path | str, *, key: bytes | None = None) -> None:
        self.root = Path(root).expanduser().resolve()
        self.key = key
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    @staticmethod
    def digest(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    @staticmethod
    def _validate(digest: str) -> str:
        if not _DIGEST_RE.match(digest):
            raise ValueError(f"invalid sha256 digest: {digest!r}")
        return digest

    def relative_path(self, digest: str) -> str:
        """Return the store-relative path for a digest (two-level fanout)."""
        self._validate(digest)
        return f"{digest[:2]}/{digest}"

    def path_for(self, digest: str) -> Path:
        return self.root / self.relative_path(digest)

    def has(self, digest: str) -> bool:
        return self.path_for(digest).is_file()

    def put(self, data: bytes) -> str:
        """Store ``data`` and return its SHA-256 digest."""
        digest = self.digest(data)
        target = self.path_for(digest)
        if target.is_file():
            try:
                if self.key is not None:
                    if decrypt(self.key, target.read_bytes()) == data:
                        return digest
                elif self._file_digest(target) == digest:
                    return digest
            except (OSError, CryptoError):
                pass
            # Corrupt existing blob: replace it with the verified bytes below.

        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temp_dir = self.root / ".tmp"
        temp_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor, temp_name = tempfile.mkstemp(dir=temp_dir, prefix="blob-")
        temp_path = Path(temp_name)
        try:
            stored = encrypt(self.key, data) if self.key is not None else data
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(stored)
                handle.flush()
                os.fsync(handle.fileno())
            temp_path.chmod(0o600)
            os.replace(temp_path, target)
        finally:
            temp_path.unlink(missing_ok=True)
        return digest

    def get(self, digest: str) -> bytes:
        """Read and verify a blob."""
        path = self.path_for(digest)
        try:
            raw = path.read_bytes()
        except FileNotFoundError as exc:
            raise BlobNotFound(digest) from exc
        if self.key is None:
            if self.digest(raw) != digest:
                raise BlobCorrupt(digest)
            return raw
        if not is_encrypted(raw):
            # A plaintext blob left by a pre-encryption install still reads.
            if self.digest(raw) != digest:
                raise BlobCorrupt(digest)
            return raw
        try:
            data = decrypt(self.key, raw)
        except CryptoError as exc:
            raise BlobCorrupt(digest) from exc
        if self.digest(data) != digest:
            raise BlobCorrupt(digest)
        return data

    def delete(self, digest: str) -> bool:
        """Delete a blob; return whether it existed."""
        path = self.path_for(digest)
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return False

    @staticmethod
    def _file_digest(path: Path) -> str:
        hasher = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                hasher.update(chunk)
        return hasher.hexdigest()


__all__ = ["BlobCorrupt", "BlobError", "BlobNotFound", "BlobStore"]
