"""Process-wide platform dependencies, held on `app.state.ctx` (no module-level globals)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.engine import Engine

from trust.platform.identity.mailer import Mailer, build_mailer
from trust.platform.identity.oidc import (
    HttpJwksProvider,
    JwksProvider,
    TrustedIssuer,
    load_trusted_issuers,
)
from trust.platform.identity.tokens import TokenService
from trust.shared.db import make_engine
from trust.shared.settings import Settings
from trust.shared.storage import ObjectStore, ObjectStorePort


@dataclass
class PlatformContext:
    settings: Settings
    engine: Engine
    mailer: Mailer
    tokens: TokenService
    jwks_provider: JwksProvider
    issuers: list[TrustedIssuer]
    objects: ObjectStorePort


def build_context(
    settings: Settings,
    engine: Engine | None = None,
    mailer: Mailer | None = None,
    jwks_provider: JwksProvider | None = None,
    objects: ObjectStorePort | None = None,
) -> PlatformContext:
    return PlatformContext(
        settings=settings,
        engine=engine or make_engine(settings.database_url.get_secret_value(), settings),
        mailer=mailer or build_mailer(settings.mailer_backend, settings.mailer_file_dir),
        tokens=TokenService(settings),
        jwks_provider=jwks_provider or HttpJwksProvider(),
        issuers=load_trusted_issuers(settings),
        objects=objects or ObjectStore(settings),
    )
