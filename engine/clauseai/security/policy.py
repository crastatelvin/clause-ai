"""Username, email, display-name, and password policy.

All checks are deterministic and offline. The bundled common-password list is a
starter set; deployments can extend it without touching code.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from importlib import resources

from .passwords import verify_password

USERNAME_MIN = 3
USERNAME_MAX = 32
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
RESERVED_USERNAMES = frozenset(
    {"admin", "root", "system", "clauseai", "api", "support", "null", "undefined"}
)

EMAIL_MAX = 254
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

DISPLAY_NAME_MAX = 64

PASSWORD_MIN = 12
PASSWORD_MAX = 128

_SEQUENCES = (
    "abcdefghijklmnopqrstuvwxyz",
    "0123456789",
    "qwertyuiop",
    "asdfghjkl",
    "zxcvbnm",
)
_REPEAT_RE = re.compile(r"(.)\1{2,}")


class PasswordPolicyError(ValueError):
    """Raised when a password fails one or more policy checks."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("; ".join(problems))


class IdentityPolicyError(ValueError):
    """Raised when a username, email, or display name is invalid."""


@lru_cache(maxsize=1)
def common_passwords() -> frozenset[str]:
    """Load the bundled common-password list (lowercase, comments skipped)."""
    text = resources.files(__package__).joinpath("common_passwords.txt").read_text("utf-8")
    return frozenset(
        line.strip().casefold()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )


def normalize_username(value: str) -> str:
    return value.strip().lower()


def validate_username(value: str) -> str:
    """Validate and return a normalized username."""
    username = normalize_username(value)
    if not (USERNAME_MIN <= len(username) <= USERNAME_MAX):
        raise IdentityPolicyError(f"username must be {USERNAME_MIN}-{USERNAME_MAX} characters")
    if not USERNAME_RE.match(username):
        raise IdentityPolicyError(
            "username must start with a letter or digit and contain only "
            "lowercase letters, digits, dots, underscores, or hyphens"
        )
    if username in RESERVED_USERNAMES:
        raise IdentityPolicyError("username is reserved")
    return username


def normalize_email(value: str | None) -> str | None:
    if value is None:
        return None
    email = value.strip().lower()
    return email or None


def validate_email(value: str | None) -> str | None:
    """Validate and return a normalized email, or ``None`` when absent."""
    email = normalize_email(value)
    if email is None:
        return None
    if len(email) > EMAIL_MAX or not EMAIL_RE.match(email):
        raise IdentityPolicyError("email address is not valid")
    local, _, domain = email.partition("@")
    if len(local) > 64 or ".." in email or domain.startswith(".") or domain.endswith("."):
        raise IdentityPolicyError("email address is not valid")
    return email


def normalize_display_name(value: str) -> str:
    """Trim, strip control characters, and collapse whitespace."""
    cleaned = "".join(" " if unicodedata.category(char).startswith("C") else char for char in value)
    return " ".join(cleaned.split())


def validate_display_name(value: str) -> str:
    name = normalize_display_name(value)
    if not (1 <= len(name) <= DISPLAY_NAME_MAX):
        raise IdentityPolicyError(f"display name must be 1-{DISPLAY_NAME_MAX} characters")
    return name


def email_local_part(email: str | None) -> str | None:
    normalized = normalize_email(email)
    if normalized is None:
        return None
    return normalized.partition("@")[0]


def _has_repeats_or_sequences(password: str) -> bool:
    lowered = password.casefold()
    if _REPEAT_RE.search(password):
        return True
    return any(
        sequence[index : index + 3] in lowered
        for sequence in _SEQUENCES
        for index in range(len(sequence) - 2)
    )


def password_strength(password: str) -> int:
    """Return a 0-4 strength estimate used by the server-side policy."""
    if not password:
        return 0
    score = 0
    if len(password) >= PASSWORD_MIN:
        score += 1
    if len(password) >= 16:
        score += 1
    classes = sum(
        (
            any(char.islower() for char in password),
            any(char.isupper() for char in password),
            any(char.isdigit() for char in password),
            any(not char.isalnum() for char in password),
        )
    )
    if classes >= 3:
        score += 1
    if password.casefold() not in common_passwords():
        score += 1
    if not _has_repeats_or_sequences(password):
        score += 1
    return min(score, 4)


def password_problems(
    password: str,
    *,
    username: str | None = None,
    email: str | None = None,
    previous_hashes: tuple[str, ...] | list[str] = (),
) -> list[str]:
    """Return every policy violation for ``password`` (empty means valid)."""
    problems: list[str] = []
    if not (PASSWORD_MIN <= len(password) <= PASSWORD_MAX):
        problems.append(f"password must be {PASSWORD_MIN}-{PASSWORD_MAX} characters")
    if any(unicodedata.category(char).startswith("C") for char in password):
        problems.append("password must not contain control characters")

    lowered = password.casefold()
    if lowered in common_passwords():
        problems.append("password is too common")

    identifiers = []
    if username:
        identifiers.append(normalize_username(username))
    local = email_local_part(email)
    if local:
        identifiers.append(local)
    if any(
        identifier and len(identifier) >= 3 and identifier in lowered for identifier in identifiers
    ):
        problems.append("password must not contain your username or email name")

    if any(verify_password(previous, password) for previous in previous_hashes):
        problems.append("password must differ from your previous passwords")

    if password_strength(password) < 3:
        problems.append("password is too weak; use a longer, less predictable phrase")

    return problems


def validate_password(
    password: str,
    *,
    username: str | None = None,
    email: str | None = None,
    previous_hashes: tuple[str, ...] | list[str] = (),
) -> None:
    """Raise :class:`PasswordPolicyError` when the password is unacceptable."""
    problems = password_problems(
        password,
        username=username,
        email=email,
        previous_hashes=previous_hashes,
    )
    if problems:
        raise PasswordPolicyError(problems)


__all__ = [
    "DISPLAY_NAME_MAX",
    "EMAIL_MAX",
    "IdentityPolicyError",
    "PASSWORD_MAX",
    "PASSWORD_MIN",
    "PasswordPolicyError",
    "RESERVED_USERNAMES",
    "USERNAME_MAX",
    "USERNAME_MIN",
    "common_passwords",
    "email_local_part",
    "normalize_display_name",
    "normalize_email",
    "normalize_username",
    "password_problems",
    "password_strength",
    "validate_display_name",
    "validate_email",
    "validate_password",
    "validate_username",
]
