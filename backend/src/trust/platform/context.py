"""Process-wide platform dependencies, held on `app.state.ctx` (no module-level globals)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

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
from trust.shared.outbox import EventSubscription, dispatch_tenant_outbox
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
    event_subscriptions: list[EventSubscription] = field(default_factory=list)

    def dispatch_outbox(self, tenant_id: uuid.UUID) -> int:
        return dispatch_tenant_outbox(self.engine, tenant_id, self.event_subscriptions)


def build_context(
    settings: Settings,
    engine: Engine | None = None,
    mailer: Mailer | None = None,
    jwks_provider: JwksProvider | None = None,
    objects: ObjectStorePort | None = None,
    event_subscriptions: list[EventSubscription] | None = None,
) -> PlatformContext:
    return PlatformContext(
        settings=settings,
        engine=engine or make_engine(settings.database_url.get_secret_value(), settings),
        mailer=mailer
        or build_mailer(
            settings.mailer_backend,
            settings.mailer_file_dir,
            smtp_host=settings.smtp_host,
            smtp_port=settings.smtp_port,
            smtp_username=settings.smtp_username,
            smtp_password=settings.smtp_password.get_secret_value()
            if settings.smtp_password
            else None,
            smtp_from_address=settings.smtp_from_address,
            smtp_use_tls=settings.smtp_use_tls,
            smtp_use_ssl=settings.smtp_use_ssl,
            smtp_max_retries=settings.smtp_max_retries,
        ),
        tokens=TokenService(settings),
        jwks_provider=jwks_provider or HttpJwksProvider(),
        issuers=load_trusted_issuers(settings),
        objects=objects or ObjectStore(settings),
        event_subscriptions=list(event_subscriptions or []),
    )
