"""API-level fixtures for identity / tenancy / authorization tests (real PostgreSQL, real RLS)."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from trust.api.app import create_app
from trust.platform.identity.mailer import CapturingMailer
from trust.platform.identity.oidc import StaticJwksProvider
from trust.shared.settings import Settings
from trust.shared.storage import InMemoryObjectStore

PASSWORD = "correct-horse-battery-42"
ROOMAN_ISSUER = "https://idp.rooman.test"
ROOMAN_AUDIENCE = "rooman-trust"


@dataclass
class Account:
    email: str
    password: str
    token: str
    tenant_id: str
    user_id: str

    @property
    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


class Api:
    def __init__(
        self,
        client: TestClient,
        mailer: CapturingMailer,
        idp_key: Any,
        objects: InMemoryObjectStore,
    ) -> None:
        self.client = client
        self.objects = objects
        self.mailer = mailer
        self.idp_key = idp_key

    # ---- helpers -----------------------------------------------------------------------
    def new_client(self) -> TestClient:
        """A second client with its own cookie jar (a separate browser)."""
        return TestClient(self.client.app)

    def register(
        self, email: str | None = None, org: str = "Acme Procurement"
    ) -> tuple[str, str]:
        email = email or f"user-{uuid.uuid4().hex[:10]}@example.com"
        r = self.client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": PASSWORD,
                "display_name": "Test User",
                "organization_name": org,
            },
        )
        assert r.status_code == 202, r.text
        return email, PASSWORD

    def login(
        self, email: str, password: str = PASSWORD, client: TestClient | None = None
    ) -> Any:
        return (client or self.client).post(
            "/api/v1/auth/login", json={"email": email, "password": password}
        )

    def signup(
        self, org: str = "Acme Procurement", client: TestClient | None = None
    ) -> Account:
        email, pw = self.register(org=org)
        r = self.login(email, pw, client)
        assert r.status_code == 200, r.text
        body = r.json()
        me = (client or self.client).get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {body['access_token']}"},
        )
        return Account(
            email, pw, body["access_token"], body["tenant_id"], me.json()["user"]["id"]
        )

    def last_link_token(self, to: str) -> str:
        for mail in reversed(self.mailer.sent):
            if mail.to == to:
                m = re.search(r"token=([\w.\-]+)", mail.body)
                if m:
                    return m.group(1)
        raise AssertionError(f"no token mail for {to}")

    def invite_and_accept(
        self, admin: Account, role_keys: list[str], org_hint: str = ""
    ) -> Account:
        email = f"member-{uuid.uuid4().hex[:10]}@example.com"
        r = self.client.post(
            "/api/v1/invitations",
            headers=admin.auth,
            json={"email": email, "role_keys": role_keys},
        )
        assert r.status_code == 201, r.text
        token = self.last_link_token(email)
        c = self.new_client()
        r = c.post(
            "/api/v1/invitations/accept",
            json={"token": token, "display_name": "Invited", "password": PASSWORD},
        )
        assert r.status_code == 200, r.text
        me = c.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {r.json()['access_token']}"},
        )
        return Account(
            email,
            PASSWORD,
            r.json()["access_token"],
            r.json()["tenant_id"],
            me.json()["user"]["id"],
        )

    def rooman_id_token(self, subject: str, email: str, **overrides: Any) -> str:
        import time

        claims: dict[str, Any] = {
            "iss": ROOMAN_ISSUER,
            "aud": ROOMAN_AUDIENCE,
            "sub": subject,
            "email": email,
            "email_verified": True,
            "iat": int(time.time()),
            "exp": int(time.time()) + 300,
        }
        claims.update(overrides)
        return jwt.encode(claims, self.idp_key, algorithm="ES256")

    def provision_compliance_officer(self, databases: Any, admin: Account) -> Account:
        from sqlalchemy import text

        member = self.invite_and_accept(admin, ["employee"])
        plat = self.signup(f"Plat {uuid.uuid4().hex[:6]}")
        with databases.owner.begin() as c:
            c.execute(
                text("UPDATE app_user SET is_platform_admin = true WHERE id = :u"),
                {"u": uuid.UUID(plat.user_id)},
            )
            mid = c.execute(
                text("SELECT id FROM membership WHERE user_id = :u AND tenant_id = :t"),
                {"u": uuid.UUID(member.user_id), "t": uuid.UUID(admin.tenant_id)},
            ).scalar_one()
        r = self.client.post(
            f"/api/v1/platform/tenants/{admin.tenant_id}/members/{mid}/compliance-officer",
            headers=plat.auth,
            json={
                "justification": "Assign designated compliance officer for integration test"
            },
        )
        assert r.status_code == 200, r.text
        return member


@pytest.fixture
def api(databases) -> Iterator[Api]:  # type: ignore[no-untyped-def]
    idp_key = ec.generate_private_key(ec.SECP256R1())
    issuers = json.dumps(
        [
            {
                "name": "rooman",
                "issuer": ROOMAN_ISSUER,
                "audience": ROOMAN_AUDIENCE,
                "jwks_uri": f"{ROOMAN_ISSUER}/jwks.json",
            }
        ]
    )
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=databases.app_url,
        migration_database_url=databases.owner_url,
        oidc_trusted_issuers=issuers,
        app_base_url="http://localhost:5173",
    )
    mailer = CapturingMailer()
    objects = InMemoryObjectStore()
    app = create_app(
        settings,
        mailer=mailer,
        jwks_provider=StaticJwksProvider({ROOMAN_ISSUER: idp_key.public_key()}),
        engine=databases.app,
        objects=objects,
    )
    with TestClient(app) as client:
        yield Api(client, mailer, idp_key, objects)
