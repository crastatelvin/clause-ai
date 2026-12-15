"""Optional blob encryption: envelope, key file, BlobStore, and migration."""

from __future__ import annotations

from pathlib import Path

import pytest

from clauseai.storage.blobs import BlobCorrupt, BlobStore
from clauseai.storage.crypto import (
    MAGIC,
    CryptoError,
    decrypt,
    encrypt,
    is_encrypted,
    key_from_env,
    load_or_create_key,
    migrate_blobs,
)

KEY = b"k" * 32


def test_envelope_round_trip_and_no_plaintext() -> None:
    plaintext = b"Acme Corp agrees to unlimited liability." * 20
    sealed = encrypt(KEY, plaintext)

    assert sealed.startswith(MAGIC)
    assert is_encrypted(sealed)
    assert plaintext not in sealed
    assert decrypt(KEY, sealed) == plaintext


def test_wrong_key_fails_closed() -> None:
    sealed = encrypt(KEY, b"secret")

    with pytest.raises(CryptoError):
        decrypt(b"w" * 32, sealed)


def test_key_file_is_0600_and_stable(tmp_path: Path) -> None:
    path = tmp_path / "keys" / "blobs.key"
    first = load_or_create_key(path)
    second = load_or_create_key(path)

    assert first == second
    assert len(first) == 32
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700


def test_key_from_env_accepts_hex_and_base64() -> None:
    assert key_from_env(KEY.hex()) == KEY
    import base64

    encoded = base64.urlsafe_b64encode(KEY).decode()
    assert key_from_env(encoded) == KEY
    with pytest.raises(CryptoError):
        key_from_env("short")


def test_encrypted_blob_is_unreadable_without_the_key(tmp_path: Path) -> None:
    store = BlobStore(tmp_path / "blobs", key=KEY)
    data = b"api_key = sk-live-1234567890"
    digest = store.put(data)

    raw = store.path_for(digest).read_bytes()
    assert is_encrypted(raw)
    assert data not in raw
    assert store.get(digest) == data

    plain = BlobStore(tmp_path / "blobs")
    with pytest.raises(BlobCorrupt):
        plain.get(digest)


def test_wrong_key_reports_corruption(tmp_path: Path) -> None:
    store = BlobStore(tmp_path / "blobs", key=KEY)
    digest = store.put(b"hello")

    with pytest.raises(BlobCorrupt):
        BlobStore(tmp_path / "blobs", key=b"x" * 32).get(digest)


def test_encrypted_put_dedupes(tmp_path: Path) -> None:
    store = BlobStore(tmp_path / "blobs", key=KEY)
    first = store.put(b"same bytes")
    second = store.put(b"same bytes")

    assert first == second
    assert len([p for p in (tmp_path / "blobs").rglob("*") if p.is_file()]) == 1


def test_migration_encrypts_plaintext_blobs(tmp_path: Path) -> None:
    plain = BlobStore(tmp_path / "blobs")
    digest = plain.put(b"legacy document")
    assert not is_encrypted(plain.path_for(digest).read_bytes())

    assert migrate_blobs(tmp_path / "blobs", KEY) == 1
    assert is_encrypted(plain.path_for(digest).read_bytes())
    assert migrate_blobs(tmp_path / "blobs", KEY) == 0

    assert BlobStore(tmp_path / "blobs", key=KEY).get(digest) == b"legacy document"


def test_mixed_store_reads_a_legacy_plaintext_blob(tmp_path: Path) -> None:
    plain = BlobStore(tmp_path / "blobs")
    digest = plain.put(b"not yet migrated")

    encrypted = BlobStore(tmp_path / "blobs", key=KEY)
    assert encrypted.get(digest) == b"not yet migrated"
