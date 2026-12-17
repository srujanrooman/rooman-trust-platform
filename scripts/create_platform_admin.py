"""Create (or promote) a platform administrator. Run with the OWNER database URL.

    TRUST_MIGRATION_DATABASE_URL=... python scripts/create_platform_admin.py EMAIL "Name"

The password is read from the TRUST_PLATFORM_ADMIN_PASSWORD environment variable (never argv,
so it does not land in shell history or process listings). The account joins a dedicated
"rooman-platform" operations tenant with NO roles: it can manage the tenant registry through
/api/v1/platform/* but has no permission over any tenant's business data.
"""

from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine, text

from trust.platform.identity.passwords import hash_password, validate_password_policy


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    email, name = sys.argv[1].strip().lower(), sys.argv[2]
    password = os.environ.get("TRUST_PLATFORM_ADMIN_PASSWORD", "")
    url = os.environ.get("TRUST_MIGRATION_DATABASE_URL")
    if not url:
        print("TRUST_MIGRATION_DATABASE_URL is required (owner role).")
        return 2
    validate_password_policy(password, email, 14)
    engine = create_engine(url)
    with engine.begin() as c:
        tenant = c.execute(
            text(
                "INSERT INTO tenant (slug, name) VALUES ('rooman-platform', 'Rooman Platform Ops')"
                " ON CONFLICT (slug) DO UPDATE SET name = tenant.name RETURNING id"
            )
        ).scalar_one()
        user = c.execute(
            text(
                "INSERT INTO app_user (email, display_name, password_hash, email_verified,"
                " is_platform_admin) VALUES (:e, :n, :h, true, true)"
                " ON CONFLICT (email) DO UPDATE SET is_platform_admin = true RETURNING id"
            ),
            {"e": email, "n": name, "h": hash_password(password)},
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO membership (tenant_id, user_id) VALUES (:t, :u)"
                " ON CONFLICT (tenant_id, user_id) DO NOTHING"
            ),
            {"t": tenant, "u": user},
        )
    print(f"platform admin ready: {email}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
