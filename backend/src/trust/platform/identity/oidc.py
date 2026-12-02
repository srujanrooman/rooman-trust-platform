"""External (Rooman / OIDC) ID-token validation.

Scope: validates an ID token issued by an allow-listed issuer using that issuer's JWKS.
It does NOT implement the browser redirect/authorization-code flow (documented gap).
Only asymmetric algorithms are accepted; "none" and HS* are rejected.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol

import jwt
from jwt import PyJWKClient

from trust.shared.errors import Unauthenticated
from trust.shared.settings import Settings

ALLOWED_ALGS = ["RS256", "ES256"]


@dataclass(frozen=True)
class TrustedIssuer:
    name: str
    issuer: str
    audience: str
    jwks_uri: str


@dataclass(frozen=True)
class ExternalClaims:
    issuer: str
    subject: str
    email: str | None
    email_verified: bool
    name: str | None


class JwksProvider(Protocol):
    def signing_key(self, issuer: TrustedIssuer, token: str) -> Any: ...


class HttpJwksProvider:
    def __init__(self) -> None:
        self._clients: dict[str, PyJWKClient] = {}

    def signing_key(self, issuer: TrustedIssuer, token: str) -> Any:
        client = self._clients.setdefault(
            issuer.jwks_uri, PyJWKClient(issuer.jwks_uri, cache_keys=True, timeout=5)
        )
        return client.get_signing_key_from_jwt(token).key


class StaticJwksProvider:
    """Test double: a fixed public key per issuer."""

    def __init__(self, keys: dict[str, Any]) -> None:
        self._keys = keys

    def signing_key(self, issuer: TrustedIssuer, token: str) -> Any:
        return self._keys[issuer.issuer]


def load_trusted_issuers(settings: Settings) -> list[TrustedIssuer]:
    raw = json.loads(settings.oidc_trusted_issuers or "[]")
    return [TrustedIssuer(**item) for item in raw]


def validate_id_token(
    token: str, issuers: list[TrustedIssuer], provider: JwksProvider
) -> ExternalClaims:
    fail = Unauthenticated("external identity token rejected")
    try:
        unverified = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError as exc:
        raise fail from exc
    iss = unverified.get("iss")
    match = next((i for i in issuers if i.issuer == iss), None)
    if match is None:
        raise fail
    try:
        key = provider.signing_key(match, token)
        c = jwt.decode(
            token,
            key,
            algorithms=ALLOWED_ALGS,
            audience=match.audience,
            issuer=match.issuer,
            options={"require": ["exp", "iat", "sub"]},
        )
    except (jwt.PyJWTError, KeyError, OSError) as exc:
        raise fail from exc
    return ExternalClaims(
        issuer=match.issuer,
        subject=str(c["sub"]),
        email=c.get("email"),
        email_verified=bool(c.get("email_verified", False)),
        name=c.get("name"),
    )
