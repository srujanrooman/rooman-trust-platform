"""Access tokens (ES256 JWT) and opaque secrets."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from trust.shared.errors import SessionInvalid
from trust.shared.settings import Settings


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass(frozen=True)
class AccessClaims:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    session_id: uuid.UUID
    jti: str


class TokenService:
    def __init__(self, settings: Settings) -> None:
        self._s = settings
        pem = settings.jwt_private_key_pem
        if pem is not None:
            key = serialization.load_pem_private_key(pem.get_secret_value().encode(), None)
            if not isinstance(key, ec.EllipticCurvePrivateKey):
                raise ValueError("JWT key must be an EC P-256 private key")
            self._key = key
        else:
            # Ephemeral key: tokens do not survive a restart. Production guard forbids this.
            self._key = ec.generate_private_key(ec.SECP256R1())
        self._public = self._key.public_key()

    def issue(self, user_id: uuid.UUID, tenant_id: uuid.UUID, session_id: uuid.UUID) -> str:
        now = datetime.now(UTC)
        claims: dict[str, Any] = {
            "iss": self._s.jwt_issuer,
            "aud": self._s.jwt_audience,
            "sub": str(user_id),
            "tid": str(tenant_id),
            "sid": str(session_id),
            "iat": now,
            "exp": now + timedelta(seconds=self._s.access_token_ttl_seconds),
            "jti": uuid.uuid4().hex,
        }
        return jwt.encode(claims, self._key, algorithm="ES256", headers={"kid": self._s.jwt_key_id})

    def verify(self, token: str) -> AccessClaims:
        try:
            c = jwt.decode(
                token,
                self._public,
                algorithms=["ES256"],  # explicit allow-list: never "none", never HS*
                audience=self._s.jwt_audience,
                issuer=self._s.jwt_issuer,
                options={"require": ["exp", "iat", "sub", "tid", "sid", "jti"]},
            )
            return AccessClaims(
                user_id=uuid.UUID(c["sub"]),
                tenant_id=uuid.UUID(c["tid"]),
                session_id=uuid.UUID(c["sid"]),
                jti=c["jti"],
            )
        except (jwt.PyJWTError, ValueError, KeyError) as exc:
            raise SessionInvalid("access token is invalid or expired") from exc

    def jwks(self) -> dict[str, Any]:
        nums = self._public.public_numbers()

        def b64(i: int) -> str:
            return urlsafe_b64encode(i.to_bytes(32, "big")).rstrip(b"=").decode()

        return {
            "keys": [
                {
                    "kty": "EC",
                    "crv": "P-256",
                    "alg": "ES256",
                    "use": "sig",
                    "kid": self._s.jwt_key_id,
                    "x": b64(nums.x),
                    "y": b64(nums.y),
                }
            ]
        }
