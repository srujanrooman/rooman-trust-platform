"""Password hashing (Argon2id) and policy."""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from trust.shared.errors import ValidationFailed

_hasher = PasswordHasher()  # argon2-cffi defaults: Argon2id, RFC 9106 low-memory profile
# Verified against when the user is unknown so timing does not reveal account existence.
DUMMY_HASH = _hasher.hash("not-a-real-password-for-timing-equalisation")

_COMMON = frozenset(
    {"password1234", "123456789012", "qwertyuiop12", "letmein12345", "administrator1"}
)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)


def validate_password_policy(password: str, email: str, min_length: int) -> None:
    if len(password) < min_length:
        raise ValidationFailed(f"password must be at least {min_length} characters")
    if len(password) > 256:
        raise ValidationFailed("password is too long")
    if password.lower() in _COMMON or password.lower() == email.lower():
        raise ValidationFailed("password is too common or matches the email")
