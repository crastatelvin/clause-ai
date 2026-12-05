"""Username, email, display-name, and password policy."""

from __future__ import annotations

import pytest

from clauseai.security.passwords import hash_password
from clauseai.security.policy import (
    IdentityPolicyError,
    PasswordPolicyError,
    email_local_part,
    normalize_display_name,
    normalize_email,
    normalize_username,
    password_problems,
    password_strength,
    validate_display_name,
    validate_email,
    validate_password,
    validate_username,
)


def test_username_normalization_and_validation() -> None:
    assert normalize_username("  Alice_01 ") == "alice_01"
    assert validate_username(" Alice_01 ") == "alice_01"

    with pytest.raises(IdentityPolicyError, match="reserved"):
        validate_username("admin")
    with pytest.raises(IdentityPolicyError):
        validate_username("ab")
    with pytest.raises(IdentityPolicyError):
        validate_username("-alice")
    with pytest.raises(IdentityPolicyError):
        validate_username("alice space")


def test_email_normalization_and_validation() -> None:
    assert normalize_email("  Alice@Example.COM ") == "alice@example.com"
    assert normalize_email("   ") is None
    assert validate_email("alice@example.com") == "alice@example.com"
    assert validate_email(None) is None
    assert email_local_part("Alice@Example.com") == "alice"

    with pytest.raises(IdentityPolicyError):
        validate_email("not-an-email")
    with pytest.raises(IdentityPolicyError):
        validate_email("alice@example")
    with pytest.raises(IdentityPolicyError):
        validate_email("alice..bob@example.com")


def test_display_name_strips_controls_and_collapses_space() -> None:
    assert normalize_display_name("  Alice\x00 \t Smith  ") == "Alice Smith"
    assert validate_display_name("Alice") == "Alice"

    with pytest.raises(IdentityPolicyError):
        validate_display_name(" \x01 ")


@pytest.mark.parametrize(
    ("password", "reason"),
    [
        ("short", "12-128"),
        ("password1234", "too common"),
        ("aaaaaaaaaaaa", "too weak"),
        ("qwertyuiopas", "too weak"),
    ],
)
def test_weak_passwords_are_rejected(password: str, reason: str) -> None:
    problems = password_problems(password)
    assert any(reason in problem for problem in problems), problems


def test_password_must_not_contain_identity() -> None:
    problems = password_problems("aliceisgreat123!", username="alice")
    assert any("username" in problem for problem in problems)

    problems = password_problems("aliceisgreat123!", email="alice@example.com")
    assert any("username" in problem for problem in problems)


def test_password_must_differ_from_history() -> None:
    previous = hash_password("purple-orbit-lantern-42")
    problems = password_problems("purple-orbit-lantern-42", previous_hashes=[previous])
    assert any("previous" in problem for problem in problems)


def test_strong_passphrases_are_accepted() -> None:
    for password in (
        "correct horse battery staple",
        "purple-orbit-lantern-42",
        "Tr0ub4dor&3x",
    ):
        assert password_strength(password) >= 3
        validate_password(password)


def test_validate_password_raises_with_all_problems() -> None:
    with pytest.raises(PasswordPolicyError) as excinfo:
        validate_password("password", username="alice")
    assert len(excinfo.value.problems) >= 2
