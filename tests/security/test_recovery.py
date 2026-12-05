"""Recovery-code generation, hashing, and single-use consumption."""

from __future__ import annotations

from clauseai.security.recovery import (
    ALPHABET,
    consume_recovery_code,
    generate_recovery_codes,
    hash_recovery_code,
    normalize_recovery_code,
    verify_recovery_code,
)
from clauseai.storage import Database
from clauseai.storage.models import RecoveryCode, User, utcnow


def _make_user(session, username: str = "alice") -> User:  # type: ignore[no-untyped-def]
    user = User(
        username=username,
        display_name="Alice",
        password_hash="not-used-here",
        password_changed_at=utcnow(),
    )
    session.add(user)
    session.flush()
    return user


def test_generate_recovery_codes_are_unique_and_formatted() -> None:
    codes = generate_recovery_codes()

    assert len(codes) == 10
    assert len(set(codes)) == 10
    for code in codes:
        assert len(code) == 14
        assert code.count("-") == 2
        assert all(character in ALPHABET or character == "-" for character in code)


def test_normalization_accepts_lowercase_and_aliases() -> None:
    assert normalize_recovery_code("abcd-efgh-jkmn") == "ABCDEFGHJKMN"
    assert normalize_recovery_code(" abcd efgh jkmn ") == "ABCDEFGHJKMN"
    assert normalize_recovery_code("oil-1234-5678") == "01112345678"


def test_hash_and_verify_round_trip() -> None:
    code = generate_recovery_codes()[0]
    encoded = hash_recovery_code(code)

    assert verify_recovery_code(code, encoded)
    assert verify_recovery_code(code.lower().replace("-", ""), encoded)
    assert not verify_recovery_code("0000-0000-0000", encoded)


def test_code_can_only_be_consumed_once(database: Database) -> None:
    codes = generate_recovery_codes()
    with database.transaction() as session:
        user = _make_user(session)
        for code in codes[:3]:
            session.add(RecoveryCode(user_id=user.id, code_hash=hash_recovery_code(code)))
        user_id = user.id

    with database.transaction() as session:
        assert consume_recovery_code(session, user_id, codes[0])

    with database.transaction() as session:
        assert not consume_recovery_code(session, user_id, codes[0])
        assert consume_recovery_code(session, user_id, codes[1])
