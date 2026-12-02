"""Authentication middleware integration point.

Bootstrap behaviour is deliberately fail-closed: any route that depends on
`get_principal` answers 401 until Step 13 wires real OIDC token validation.
There is NO development bypass, so nothing built on this can silently ship
unauthenticated.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException, status


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    kind: Literal["human", "service", "ai"]
    permissions: frozenset[str]


class AuthenticationNotConfigured(HTTPException):
    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="authentication is not configured yet (Step 13)",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_principal() -> Principal:
    raise AuthenticationNotConfigured()
