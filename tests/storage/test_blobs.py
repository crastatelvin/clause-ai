"""Content-addressed blob store behavior."""

from __future__ import annotations

from pathlib import Path

import pytest

from clauseai.storage.blobs import BlobCorrupt, BlobNotFound, BlobStore


def _files(root: Path) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file()]


def test_put_get_and_dedupe(tmp_path: Path) -> None:
    store = BlobStore(tmp_path / "blobs")
    data = b"the quick brown fox" * 100
    digest = store.put(data)

    assert len(digest) == 64
    assert store.has(digest)
    assert store.get(digest) == data
    assert store.path_for(digest).read_bytes() == data
    assert store.path_for(digest).stat().st_mode & 0o777 == 0o600

    assert store.put(data) == digest
    assert len(_files(store.root)) == 1


def test_missing_blob_raises_not_found(tmp_path: Path) -> None:
    store = BlobStore(tmp_path / "blobs")
    missing = "0" * 64

    assert not store.has(missing)
    with pytest.raises(BlobNotFound):
        store.get(missing)


def test_tampered_blob_is_detected(tmp_path: Path) -> None:
    store = BlobStore(tmp_path / "blobs")
    digest = store.put(b"original")
    store.path_for(digest).write_bytes(b"tampered")

    with pytest.raises(BlobCorrupt):
        store.get(digest)

    # A subsequent put repairs the blob from verified bytes.
    assert store.put(b"original") == digest
    assert store.get(digest) == b"original"


def test_delete_reports_whether_the_blob_existed(tmp_path: Path) -> None:
    store = BlobStore(tmp_path / "blobs")
    digest = store.put(b"delete me")

    assert store.delete(digest)
    assert not store.delete(digest)
    assert not store.has(digest)


def test_invalid_digest_is_rejected(tmp_path: Path) -> None:
    store = BlobStore(tmp_path / "blobs")

    with pytest.raises(ValueError):
        store.path_for("../../etc/passwd")
    with pytest.raises(ValueError):
        store.path_for("ABC")
