"""Argon2id hashing, verification, pepper, and rehash detection."""

from __future__ import annotations

from argon2 import PasswordHasher

from clauseai.security.passwords import (
    DUMMY_HASH,
    DUMMY_PASSWORD,
    dummy_verify,
    hash_password,
    needs_rehash,
    verify_password,
)


def test_hash_and_verify_round_trip() -> None:
    encoded = hash_password("correct horse battery staple")

    assert encoded.startswith("$argon2id$")
    assert verify_password(encoded, "correct horse battery staple")
    assert not verify_password(encoded, "wrong password")


def test_verify_rejects_malformed_hash() -> None:
    assert not verify_password("not-a-hash", "anything")


def test_needs_rehash_detects_lower_parameters() -> None:
    weak = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    old_hash = weak.hash("correct horse battery staple")

    assert needs_rehash(old_hash)
    assert not needs_rehash(hash_password("correct horse battery staple"))
    assert needs_rehash("not-a-hash")


def test_pepper_changes_the_credential() -> None:
    encoded = hash_password("correct horse battery staple", pepper="server-pepper")

    assert verify_password(encoded, "correct horse battery staple", pepper="server-pepper")
    assert not verify_password(encoded, "correct horse battery staple")
    assert not verify_password(encoded, "correct horse battery staple", pepper="other")


def test_dummy_hash_is_a_real_verification() -> None:
    assert DUMMY_HASH.startswith("$argon2id$")
    assert dummy_verify(DUMMY_PASSWORD)
    assert not dummy_verify("anything")
