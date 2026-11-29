"""JWT authentication for the DesignSpace REST API (Task #10).

Flow: the provisioned account API key (services/api/secrets/token) is exchanged once at
POST /api/v1/auth/token for a short-lived JWT; every business request then carries
`Authorization: Bearer <JWT>`. The API key itself is no longer accepted on business routes.

Tokens are signed with HS256 (HMAC-SHA256) using a 256-bit random key that exists only on
the server (services/api/secrets/jwt-signing-key). Verification pins the algorithm, the
issuer and the audience and requires exp, nbf, iat, sub and jti.
"""
from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt

ALGORITHM = 'HS256'
ISSUER = 'designspace-api'
AUDIENCE = 'designspace-dashboard'
LEEWAY_SECONDS = 30
REQUIRED_CLAIMS = ['exp', 'nbf', 'iat', 'iss', 'aud', 'sub', 'jti']
MIN_KEY_BYTES = 32


class AuthError(Exception):
    """Authentication failed; the message is safe to return to the client."""


def load_signing_key(raw: str) -> bytes:
    key = raw.strip().encode()
    if len(key) < MIN_KEY_BYTES:
        raise ValueError(f'JWT signing key must be at least {MIN_KEY_BYTES} bytes')
    return key


def account_for_api_key(accounts: list[dict], api_key: str) -> dict | None:
    """Find the account whose stored SHA-256 hash matches the API key (constant-time compare)."""
    digest = hashlib.sha256(api_key.encode()).hexdigest()
    found = None
    for item in accounts:
        if hmac.compare_digest(digest, item['token_sha256']):
            found = item
    return found


def issue_token(account: dict, key: bytes, ttl: timedelta, now: datetime | None = None) -> tuple[str, int]:
    """Return (JWT, lifetime in seconds) for an authenticated account."""
    now = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    claims = {
        'iss': ISSUER,
        'aud': AUDIENCE,
        'sub': account['account_id'],
        'wid': account['workspace_id'],
        'did': account['device_id'],
        'iat': now,
        'nbf': now,
        'exp': now + ttl,
        'jti': uuid4().hex,
    }
    return jwt.encode(claims, key, algorithm=ALGORITHM, headers={'typ': 'JWT'}), int(ttl.total_seconds())


def verify_token(token: str, key: bytes, accounts: list[dict]) -> dict:
    """Validate a JWT and return the matching, still-provisioned account."""
    try:
        claims = jwt.decode(token, key, algorithms=[ALGORITHM], audience=AUDIENCE, issuer=ISSUER,
                            leeway=LEEWAY_SECONDS, options={'require': REQUIRED_CLAIMS})
    except jwt.ExpiredSignatureError:
        raise AuthError('Token expired') from None
    except jwt.InvalidTokenError:
        raise AuthError('Invalid token') from None
    for item in accounts:
        if (item['account_id'] == claims['sub'] and item['workspace_id'] == claims.get('wid')
                and item['device_id'] == claims.get('did')):
            return item
    raise AuthError('Invalid token')   # account removed or re-provisioned since the token was issued
