"""
Token helpers for the desktop call-recording agent.

Tokens look like  rcl_<43 url-safe chars>.  They carry 256 bits of randomness,
so a plain SHA-256 is enough to store them (no password stretching needed).
"""
import hashlib
import hmac
import secrets
from typing import Optional

TOKEN_PREFIX = "rcl_"


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def display_prefix(token: str) -> str:
    """Safe-to-show start of a token, for telling tokens apart in a list."""
    return token[: len(TOKEN_PREFIX) + 4]


def bearer_token(authorization: Optional[str]) -> Optional[str]:
    """The agent token from an Authorization header, or None if it is not one."""
    if not authorization:
        return None
    scheme, _, value = authorization.partition(" ")
    value = value.strip()
    if scheme.lower() != "bearer" or not value.startswith(TOKEN_PREFIX):
        return None
    return value


def hashes_match(a: str, b: str) -> bool:
    return hmac.compare_digest(a, b)
