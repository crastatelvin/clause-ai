"""Document and version repository round trips."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from sqlalchemy import func, select

from clauseai.storage import Database
from clauseai.storage.blobs import BlobCorrupt, BlobStore
from clauseai.storage.models import Document, DocumentVersion, User, utcnow
from clauseai.storage.repositories import DocumentNotFound, DocumentRepository


def _user(session, username: str) -> str:  # type: ignore[no-untyped-def]
    user = User(
        username=username,
        display_name=username.title(),
        password_hash="hash",
        password_changed_at=utcnow(),
    )
    session.add(user)
    session.flush()
    return user.id


def test_create_read_and_hash_match(database: Database, tmp_path: Path) -> None:
    blobs = BlobStore(tmp_path / "blobs")
    data = b"# Contract\n\nHello world.\n"

    with database.transaction() as session:
        record = DocumentRepository(session, blobs).create(
            filename="contract.md",
            mime="text/markdown",
            data=data,
        )
        document_id = record.id

        assert record.sha256 == hashlib.sha256(data).hexdigest()
        assert record.size_bytes == len(data)
        assert record.blob_path == blobs.relative_path(record.sha256 or "")
        assert DocumentRepository(session, blobs).read(document_id) == data

        versions = DocumentRepository(session, blobs).versions(document_id)
        assert [version.version for version in versions] == [1]
        assert versions[0].sha256 == record.sha256


def test_identical_content_is_deduped_per_user(database: Database, tmp_path: Path) -> None:
    blobs = BlobStore(tmp_path / "blobs")
    data = b"identical bytes"

    with database.transaction() as session:
        alice = _user(session, "alice")
        bob = _user(session, "bob")
        repository = DocumentRepository(session, blobs)

        first = repository.create(filename="a.txt", mime="text/plain", data=data, user_id=alice)
        second = repository.create(filename="b.txt", mime="text/plain", data=data, user_id=alice)
        other = repository.create(filename="c.txt", mime="text/plain", data=data, user_id=bob)

        assert first.id == second.id
        assert other.id != first.id
        assert session.scalar(select(func.count()).select_from(Document)) == 2

    assert len([path for path in blobs.root.rglob("*") if path.is_file()]) == 1


def test_add_version_updates_latest_and_keeps_history(
    database: Database, tmp_path: Path
) -> None:
    blobs = BlobStore(tmp_path / "blobs")

    with database.transaction() as session:
        repository = DocumentRepository(session, blobs)
        document = repository.create(filename="v.txt", mime="text/plain", data=b"version one")
        version = repository.add_version(document.id, b"version two")

        assert version.version == 2
        assert repository.read(document.id) == b"version two"
        assert repository.read(document.id, version=1) == b"version one"
        assert [item.version for item in repository.versions(document.id)] == [1, 2]


def test_soft_delete_hides_but_keeps_blob(database: Database, tmp_path: Path) -> None:
    blobs = BlobStore(tmp_path / "blobs")

    with database.transaction() as session:
        repository = DocumentRepository(session, blobs)
        document = repository.create(filename="gone.txt", mime="text/plain", data=b"bye")
        digest = document.sha256 or ""

        assert repository.soft_delete(document.id)
        assert not repository.soft_delete(document.id)
        assert repository.get(document.id) is None
        assert repository.list_documents() == []
        assert repository.get(document.id, include_deleted=True) is not None
        with pytest.raises(DocumentNotFound):
            repository.read(document.id)
        assert blobs.has(digest)
        assert repository.restore(document.id)


def test_tampered_blob_is_reported(database: Database, tmp_path: Path) -> None:
    blobs = BlobStore(tmp_path / "blobs")

    with database.transaction() as session:
        repository = DocumentRepository(session, blobs)
        document = repository.create(filename="t.txt", mime="text/plain", data=b"good")
        blobs.path_for(document.sha256 or "").write_bytes(b"bad")

        with pytest.raises(BlobCorrupt):
            repository.read(document.id)


def test_hard_delete_cascades_versions(database: Database, tmp_path: Path) -> None:
    blobs = BlobStore(tmp_path / "blobs")

    with database.transaction() as session:
        repository = DocumentRepository(session, blobs)
        document = repository.create(filename="c.txt", mime="text/plain", data=b"cascade")
        document_id = document.id

    with database.transaction() as session:
        row = session.get(Document, document_id)
        assert row is not None
        session.delete(row)

    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(DocumentVersion)) == 0
