"""Argon2id password hashing with rehash-on-login support.

Parameters follow docs/AUTH.md: 64 MiB memory, 3 iterations, 2 lanes, 32-byte
hash, 16-byte salt. The encoded hash stores the parameters, so raising them
later only requires :func:`needs_rehash` checks during login.
"""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from argon2.low_level import Type

TIME_COST = 3
MEMORY_COST = 65536
PARALLELISM = 2
HASH_LEN = 32
SALT_LEN = 16

_hasher = PasswordHasher(
    time_cost=TIME_COST,
    memory_cost=MEMORY_COST,
    parallelism=PARALLELISM,
    hash_len=HASH_LEN,
    salt_len=SALT_LEN,
    type=Type.ID,
)

# Used to equalize login timing when the account does not exist. The plaintext
# is intentionally public and never accepted as a credential.
DUMMY_PASSWORD = "clauseai-dummy-password"
DUMMY_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=2$XDMACA0l4fbWtoyn9ZIdkQ$"
    "SIqesiP5mz7ZE8fqMEvnf7PDs0hfGV+nIRmFf1UvpHQ"
)


def _peppered(password: str, pepper: str | None) -> str:
    return f"{password}{pepper}" if pepper else password


def hash_password(password: str, *, pepper: str | None = None) -> str:
    """Hash a password with Argon2id and the current policy parameters."""
    return _hasher.hash(_peppered(password, pepper))


def verify_password(password_hash: str, password: str, *, pepper: str | None = None) -> bool:
    """Verify a password against an encoded Argon2id hash.

    Malformed or unsupported hashes return ``False`` instead of raising, so a
    corrupt row cannot turn a login attempt into a 500.
    """
    try:
        return _hasher.verify(password_hash, _peppered(password, pepper))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """Return ``True`` when the stored hash is below the current parameters."""
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def dummy_verify(password: str, *, pepper: str | None = None) -> bool:
    """Run a real verification against a fixed hash for timing equalization."""
    return verify_password(DUMMY_HASH, password, pepper=pepper)


__all__ = [
    "DUMMY_HASH",
    "DUMMY_PASSWORD",
    "HASH_LEN",
    "MEMORY_COST",
    "PARALLELISM",
    "SALT_LEN",
    "TIME_COST",
    "dummy_verify",
    "hash_password",
    "needs_rehash",
    "verify_password",
]
