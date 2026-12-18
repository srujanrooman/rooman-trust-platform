"""Entity link layer: typed cross-module links, visibility, human verification, isolation."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import text
from tests.integration.conftest import Api

pytestmark = pytest.mark.integration

L = "/api/v1/links"


def _vendor(api: Api, h: dict[str, str], name: str = "Nimbus Hosting Pvt Ltd") -> str:
    r = api.client.post(
        "/api/v1/vendors",
        headers=h,
        json={
            "legal_name": name,
            "category": "Cloud",
            "country": "IN",
            "contact_name": "Priya Nair",
            "contact_email": "priya@nimbus.example",
        },
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def _control(api: Api, h: dict[str, str], code: str = "CC6.1") -> str:
    r = api.client.post(
        "/api/v1/privacy/controls",
        headers=h,
        json={
            "control_code": code,
            "framework": "soc2",
            "title": "Logical access",
            "description": "d",
        },
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def _body(
    from_type: str, from_id: str, to_type: str, to_id: str, relation: str = "governs"
) -> dict[str, Any]:
    return {
        "from_type": from_type,
        "from_id": from_id,
        "to_type": to_type,
        "to_id": to_id,
        "relation": relation,
    }


@pytest.fixture
def world(api: Api, databases: Any) -> Any:
    """A tenant with a vendor (made by the admin), a control and a compliance officer."""
    admin = api.signup("Links Org")
    officer = api.provision_compliance_officer(databases, admin)
    vendor = _vendor(api, admin.auth)
    control = _control(api, officer.auth)
    return type("World", (), {"admin": admin, "officer": officer, "v": vendor, "c": control})()


def test_create_list_both_directions_and_duplicates(world: Any, api: Api) -> None:
    h = world.officer.auth
    r = api.client.post(L, headers=h, json=_body("compliance_control", world.c, "vendor", world.v))
    assert r.status_code == 201, r.text
    link = r.json()
    assert link["origin"] == "human" and link["verified"] is True  # human links are verified

    out = api.client.get(
        L, headers=h, params={"entity_type": "compliance_control", "entity_id": world.c}
    )
    assert [(i["direction"], i["other"]["type"]) for i in out.json()["items"]] == [
        ("out", "vendor")
    ]
    inc = api.client.get(L, headers=h, params={"entity_type": "vendor", "entity_id": world.v})
    assert [(i["direction"], i["other"]["id"]) for i in inc.json()["items"]] == [("in", world.c)]

    dup = api.client.post(
        L, headers=h, json=_body("compliance_control", world.c, "vendor", world.v)
    )
    assert dup.status_code == 409


def test_validation_rules(world: Any, api: Api) -> None:
    h = world.officer.auth
    ghost = str(uuid.uuid4())

    def post(body: dict[str, Any]) -> Any:
        return api.client.post(L, headers=h, json=body)

    assert post(_body("vendor", world.v, "vendor", world.v)).status_code == 422  # self link
    assert post(_body("nope", world.v, "vendor", ghost)).status_code == 422  # unknown type
    assert post(_body("vendor", world.v, "compliance_control", world.c, "wat")).status_code == 422
    assert post(_body("vendor", world.v, "compliance_control", ghost)).status_code == 404
    bad = _body("vendor", world.v, "compliance_control", world.c)
    assert post({**bad, "confidence": 3}).status_code == 422


def test_symmetric_relation_rejects_the_reversed_duplicate(world: Any, api: Api) -> None:
    h = world.officer.auth
    a = api.client.post(
        L,
        headers=h,
        json=_body("vendor", world.v, "compliance_control", world.c, "relates_to"),
    )
    assert a.status_code == 201, a.text
    b = api.client.post(
        L,
        headers=h,
        json=_body("compliance_control", world.c, "vendor", world.v, "relates_to"),
    )
    assert b.status_code == 409
    # A directed relation in the opposite direction is a different link and is allowed.
    d1 = api.client.post(
        L,
        headers=h,
        json=_body("vendor", world.v, "compliance_control", world.c, "depends_on"),
    )
    d2 = api.client.post(
        L,
        headers=h,
        json=_body("compliance_control", world.c, "vendor", world.v, "depends_on"),
    )
    assert d1.status_code == 201 and d2.status_code == 201


def test_remove_is_soft_and_frees_the_slot(world: Any, api: Api, databases: Any) -> None:
    h = world.officer.auth
    body = _body("compliance_control", world.c, "vendor", world.v)
    link = api.client.post(L, headers=h, json=body).json()
    assert api.client.delete(f"{L}/{link['id']}", headers=h).status_code == 200
    assert api.client.delete(f"{L}/{link['id']}", headers=h).status_code == 404
    assert (
        api.client.get(L, headers=h, params={"entity_type": "vendor", "entity_id": world.v}).json()[
            "items"
        ]
        == []
    )
    with databases.owner.begin() as c:
        kept = c.execute(
            text("SELECT removed_at IS NOT NULL FROM entity_link WHERE id = :i"),
            {"i": uuid.UUID(link["id"])},
        ).scalar_one()
    assert kept is True  # the row stays for the audit trail
    assert api.client.post(L, headers=h, json=body).status_code == 201  # can be re-created


def test_permissions_and_visibility(world: Any, api: Api) -> None:
    ho = world.officer.auth
    api.client.post(L, headers=ho, json=_body("compliance_control", world.c, "vendor", world.v))

    employee = api.invite_and_accept(world.admin, ["employee"])
    assert (
        api.client.get(
            L,
            headers=employee.auth,
            params={"entity_type": "vendor", "entity_id": world.v},
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            L,
            headers=employee.auth,
            json=_body("vendor", world.v, "compliance_control", world.c),
        ).status_code
        == 403
    )

    auditor = api.invite_and_accept(world.admin, ["auditor"])
    got = api.client.get(
        L, headers=auditor.auth, params={"entity_type": "vendor", "entity_id": world.v}
    )
    assert got.status_code == 200 and len(got.json()["items"]) == 1
    assert (
        api.client.post(
            L,
            headers=auditor.auth,
            json=_body("vendor", world.v, "compliance_control", world.c, "depends_on"),
        ).status_code
        == 403
    )

    # A contract approver holds link.read and vendor.read but not privacy.read: the link to
    # the control is hidden, and the control itself cannot be used as the query subject.
    approver = api.invite_and_accept(world.admin, ["contract_approver"])
    seen = api.client.get(
        L, headers=approver.auth, params={"entity_type": "vendor", "entity_id": world.v}
    )
    assert seen.status_code == 200 and seen.json()["items"] == []
    assert (
        api.client.get(
            L,
            headers=approver.auth,
            params={"entity_type": "compliance_control", "entity_id": world.c},
        ).status_code
        == 403
    )


def test_ai_proposed_link_needs_human_verification(world: Any, api: Api) -> None:
    from trust.platform.authorization.policy import Principal
    from trust.platform.links import service
    from trust.shared.errors import Forbidden

    ctx = api.client.app.state.ctx  # type: ignore[attr-defined]
    ai = Principal(
        user_id=uuid.UUID(world.officer.user_id),
        tenant_id=uuid.UUID(world.officer.tenant_id),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="ai",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset(
            {"link.read", "link.manage", "link.verify", "vendor.read", "privacy.read"}
        ),
        is_platform_admin=False,
        correlation_id="t",
    )
    link = service.create_link(
        ctx,
        ai,
        from_type="compliance_control",
        from_id=uuid.UUID(world.c),
        to_type="vendor",
        to_id=uuid.UUID(world.v),
        relation="evidences",
        confidence=0.7,
    )
    assert link["origin"] == "ai" and link["verified"] is False and link["confidence"] == 0.7
    with pytest.raises(Forbidden):
        service.verify_link(ctx, ai, uuid.UUID(link["id"]))  # link.verify is human only

    h = world.officer.auth
    q = {"entity_type": "vendor", "entity_id": world.v}
    assert api.client.get(L, headers=h, params={**q, "verified_only": True}).json()["items"] == []
    assert len(api.client.get(L, headers=h, params=q).json()["items"]) == 1
    ok = api.client.post(f"{L}/{link['id']}/verify", headers=h)
    assert ok.status_code == 200 and ok.json()["verified"] is True
    assert api.client.post(f"{L}/{link['id']}/verify", headers=h).status_code == 409
    assert (
        len(api.client.get(L, headers=h, params={**q, "verified_only": True}).json()["items"]) == 1
    )


def test_links_are_tenant_isolated(world: Any, api: Api, databases: Any) -> None:
    h = world.officer.auth
    link = api.client.post(
        L, headers=h, json=_body("compliance_control", world.c, "vendor", world.v)
    ).json()
    other_admin = api.signup("Links Tenant B")
    other = api.provision_compliance_officer(databases, other_admin)
    # Tenant B cannot see, verify or remove tenant A's link, nor link tenant A's records.
    q = {"entity_type": "vendor", "entity_id": world.v}
    assert api.client.get(L, headers=other.auth, params=q).status_code == 404
    assert api.client.post(f"{L}/{link['id']}/verify", headers=other.auth).status_code == 404
    assert api.client.delete(f"{L}/{link['id']}", headers=other.auth).status_code == 404
    cross = api.client.post(
        L,
        headers=other.auth,
        json=_body("compliance_control", world.c, "vendor", world.v),
    )
    assert cross.status_code == 404
    with databases.owner.begin() as c:
        counts = dict(
            c.execute(text("SELECT tenant_id::text, count(*) FROM entity_link GROUP BY 1")).all()
        )
    assert counts.get(world.admin.tenant_id) == 1
    assert other.tenant_id not in counts  # nothing was written for tenant B


def test_audit_trail_and_type_catalogue(world: Any, api: Api, databases: Any) -> None:
    h = world.officer.auth
    link = api.client.post(
        L, headers=h, json=_body("compliance_control", world.c, "vendor", world.v)
    ).json()
    api.client.delete(f"{L}/{link['id']}", headers=h)
    with databases.owner.begin() as c:
        actions = {
            r[0]
            for r in c.execute(
                text("SELECT action FROM audit_event WHERE resource_kind = 'entity_link'")
            )
        }
    assert {"link.created", "link.removed"} <= actions

    types = api.client.get(f"{L}/types", headers=h).json()
    assert {t["key"] for t in types["entity_types"]} >= {
        "vendor",
        "contract",
        "compliance_control",
    }
    assert any(r["key"] == "relates_to" and r["symmetric"] for r in types["relations"])


def test_every_registered_entity_table_has_id_and_tenant_columns(
    databases: Any,
) -> None:
    from trust.platform.links.registry import ENTITY_TYPES

    with databases.owner.begin() as c:
        for et in ENTITY_TYPES.values():
            cols = {
                r[0]
                for r in c.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = :t"
                    ),
                    {"t": et.table},
                )
            }
            assert {"id", "tenant_id"} <= cols, et.table
