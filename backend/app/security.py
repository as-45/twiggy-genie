import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Argon2 is slow on purpose, so stolen hashes are hard to crack."""
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def new_token() -> str:
    """A long random string. 'tg_' makes Twiggy tokens easy to spot."""
    return "tg_" + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Tokens are random enough that a fast hash (SHA-256) is safe here."""
    return hashlib.sha256(token.encode()).hexdigest()