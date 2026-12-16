"""Argon2 password hashing and verification."""

from pwdlib import PasswordHash

_password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    """Return a salted Argon2 hash suitable for storing in UserAccount."""
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Compare a candidate password with its stored password hash."""
    return _password_hash.verify(password, password_hash)
