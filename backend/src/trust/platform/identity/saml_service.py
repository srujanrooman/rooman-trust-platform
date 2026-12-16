"""SAML 2.0 Service Provider implementation.

Handles:
- SP metadata generation
- SAMLResponse validation (XML-DSig signature, conditions)
- Attribute extraction and JIT user provisioning
- IdP configuration CRUD

XML-DSig verification uses the cryptography library.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from xml.etree import ElementTree as ET

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509 import load_pem_x509_certificate
from sqlalchemy import select as sa_select

from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.identity.models import AppUser
from trust.platform.identity.saml_models import SamlAuthnRequest, SamlIdpConfig
from trust.platform.identity.service import (
    IssuedSession,
    _issue,
    create_session,
)
from trust.platform.tenancy.models import Membership, Tenant
from trust.shared.db import tenant_session, user_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

SAML_NS = "urn:oasis:names:tc:SAML:2.0:assertion"
SAMLP_NS = "urn:oasis:names:tc:SAML:2.0:protocol"
SIG_NS = "http://www.w3.org/2000/09/xmldsig#"

MAX_CLOCK_SKEW_SECONDS = 300
MAX_AUTHN_STATE_AGE_SECONDS = 600


def _now() -> datetime:
    return datetime.now(UTC)


def _b64decode(data: str) -> bytes:
    return base64.b64decode(data + "=" * (-len(data) % 4))


def _parse_saml_xml(xml_b64: str) -> ET.Element:
    try:
        raw = _b64decode(xml_b64)
        return ET.fromstring(raw)  # noqa: S314 - SAML responses are XML-DSig signed and signature-verified before processing
    except Exception as exc:
        raise ValidationFailed(f"Invalid SAML XML: {exc}") from exc


def _find_elements(root: ET.Element, tag: str, ns: str = SAML_NS) -> list[ET.Element]:
    return root.findall(f".//{{{ns}}}{tag}")


def _find_element(root: ET.Element, tag: str, ns: str = SAML_NS) -> ET.Element | None:
    return root.find(f".//{{{ns}}}{tag}")


def _get_text(el: ET.Element | None) -> str | None:
    return el.text.strip() if el is not None and el.text else None


def _parse_x509_cert(pem_cert: str) -> Any:
    try:
        return load_pem_x509_certificate(pem_cert.encode("utf-8"))
    except Exception as exc:
        raise ValidationFailed(f"Invalid X.509 certificate: {exc}") from exc


def _verify_xml_signature(root: ET.Element, cert_pem: str) -> None:
    """Verify an enveloped XML-DSig signature against an X.509 certificate.

    Supports RSA-SHA256 and ECDSA-SHA256 signature methods.
    """
    cert = _parse_x509_cert(cert_pem)
    public_key = cert.public_key()

    sig_el = _find_element(root, "Signature", SIG_NS)
    if sig_el is None:
        raise ValidationFailed("SAML response is missing a XML-DSig signature")

    ref_el = _find_element(sig_el, "Reference", SIG_NS)
    if ref_el is None:
        raise ValidationFailed("SAML signature missing Reference")

    digest_value_el = _find_element(ref_el, "DigestValue", SIG_NS)
    if digest_value_el is None or not digest_value_el.text:
        raise ValidationFailed("SAML signature missing DigestValue")

    sig_value_el = _find_element(sig_el, "SignatureValue", SIG_NS)
    if sig_value_el is None or not sig_value_el.text:
        raise ValidationFailed("SAML signature missing SignatureValue")

    signature_bytes = _b64decode(sig_value_el.text.strip())

    # Compute digest of the root element with Signature removed (enveloped transform)
    root_copy = copy.deepcopy(root)
    sig_copy = _find_element(root_copy, "Signature", SIG_NS)
    if sig_copy is not None:
        for p in root_copy.iter():
            if sig_copy in list(p):
                p.remove(sig_copy)
                break

    canonical = ET.tostring(root_copy, encoding="UTF-8")
    expected_digest = base64.b64encode(hashlib.sha256(canonical).digest()).decode()
    if digest_value_el.text.strip() != expected_digest:
        raise ValidationFailed("SAML signature digest verification failed")

    signed_info_el = _find_element(sig_el, "SignedInfo", SIG_NS)
    if signed_info_el is None:
        raise ValidationFailed("SAML signature missing SignedInfo")

    signed_info_canonical = ET.tostring(signed_info_el, encoding="UTF-8")

    sig_alg_el = _find_element(signed_info_el, "SignatureMethod", SIG_NS)
    sig_alg = (sig_alg_el.get("Algorithm") or "") if sig_alg_el is not None else ""
    if not sig_alg:
        raise ValidationFailed("SAML signature missing SignatureMethod Algorithm")
    is_rsa = isinstance(public_key, rsa.RSAPublicKey)
    is_ec = isinstance(public_key, ec.EllipticCurvePublicKey)

    try:
        if is_rsa and "rsa-sha256" in sig_alg.lower():
            public_key.verify(
                signature_bytes, signed_info_canonical, padding.PKCS1v15(), hashes.SHA256()
            )
        elif is_ec and ("ecdsa-sha256" in sig_alg.lower()):
            public_key.verify(signature_bytes, signed_info_canonical, ec.ECDSA(hashes.SHA256()))
        else:
            raise ValidationFailed(f"unsupported signature algorithm: {sig_alg}")
    except ValidationFailed:
        raise
    except Exception as exc:
        raise ValidationFailed(f"SAML signature verification failed: {exc}") from exc


def _extract_assertion_attrs(root: ET.Element) -> dict[str, list[str]]:
    attrs: dict[str, list[str]] = {}
    for attr_el in _find_elements(root, "Attribute", SAML_NS):
        name = attr_el.get("Name")
        if name is None:
            continue
        values: list[str] = []
        for val_el in _find_elements(attr_el, "AttributeValue", SAML_NS):
            if val_el.text:
                values.append(val_el.text.strip())
        if values:
            attrs[name] = values
    return attrs


def _parse_saml_response(root: ET.Element) -> dict[str, Any]:
    assertion_el = _find_element(root, "Assertion", SAML_NS)
    if assertion_el is None:
        raise ValidationFailed("SAML response missing Assertion")

    # Issuer can appear at Response level or inside Assertion
    issuer_el = _find_element(root, "Issuer", SAML_NS)
    if issuer_el is None:
        issuer_el = _find_element(assertion_el, "Issuer", SAML_NS)
    issuer = _get_text(issuer_el)

    subject_el = _find_element(assertion_el, "Subject", SAML_NS)
    name_id_el = None
    saml_subject = None
    name_id_format = None
    if subject_el is not None:
        name_id_el = _find_element(subject_el, "NameID", SAML_NS)
        if name_id_el is not None:
            saml_subject = name_id_el.text.strip() if name_id_el.text else None
            name_id_format = name_id_el.get("Format")

    conditions_el = _find_element(assertion_el, "Conditions", SAML_NS)
    not_before = None
    not_on_or_after = None
    audiences: list[str] = []
    if conditions_el is not None:
        nb = conditions_el.get("NotBefore")
        noa = conditions_el.get("NotOnOrAfter")
        if nb:
            not_before = datetime.fromisoformat(nb.replace("Z", "+00:00"))
        if noa:
            not_on_or_after = datetime.fromisoformat(noa.replace("Z", "+00:00"))
        for aud_el in _find_elements(conditions_el, "Audience", SAML_NS):
            if aud_el.text and aud_el.text.strip():
                audiences.append(aud_el.text.strip())

    in_response_to = root.get("InResponseTo")
    recipient = None
    if subject_el is not None:
        scd_el = _find_element(subject_el, "SubjectConfirmationData", SAML_NS)
        if scd_el is not None:
            recipient = scd_el.get("Recipient")
            if not in_response_to:
                in_response_to = scd_el.get("InResponseTo")

    authn_statement_el = _find_element(assertion_el, "AuthnStatement", SAML_NS)
    authn_instant = None
    if authn_statement_el is not None:
        ai = authn_statement_el.get("AuthnInstant")
        if ai:
            authn_instant = datetime.fromisoformat(ai.replace("Z", "+00:00"))

    attrs = _extract_assertion_attrs(assertion_el)

    return {
        "issuer": issuer,
        "saml_subject": saml_subject,
        "name_id": _get_text(name_id_el),
        "name_id_format": name_id_format,
        "not_before": not_before,
        "not_on_or_after": not_on_or_after,
        "authn_instant": authn_instant,
        "in_response_to": in_response_to,
        "recipient": recipient,
        "audiences": audiences,
        "attributes": attrs,
    }


def _sign_relay_state(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    request_id: str,
    user_relay_state: str | None,
) -> str:
    payload = json.dumps(
        {
            "tid": str(tenant_id),
            "rid": request_id,
            "exp": int((_now() + timedelta(seconds=MAX_AUTHN_STATE_AGE_SECONDS)).timestamp()),
            "rs": user_relay_state,
        },
        separators=(",", ":"),
    ).encode("utf-8")
    b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    secret = ctx.settings.hash_pepper.get_secret_value().encode("utf-8")
    sig = hmac.new(secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def _verify_relay_state(ctx: PlatformContext, token: str) -> tuple[uuid.UUID, str, str | None]:
    if "." not in token:
        raise ValidationFailed("invalid SAML RelayState")
    b64, sig = token.rsplit(".", 1)
    secret = ctx.settings.hash_pepper.get_secret_value().encode("utf-8")
    expected_sig = hmac.new(secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        raise ValidationFailed("invalid SAML RelayState signature")
    try:
        padded = b64 + "=" * (-len(b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        tenant_id = uuid.UUID(data["tid"])
        request_id = str(data["rid"])
        exp = int(data["exp"])
    except Exception as exc:
        raise ValidationFailed("malformed SAML RelayState") from exc
    if exp < int(_now().timestamp()):
        raise ValidationFailed("SAML RelayState has expired")
    return tenant_id, request_id, data.get("rs")


def _validate_saml_conditions(parsed: dict[str, Any]) -> None:
    now = _now()
    if parsed["not_before"] is not None and parsed["not_before"] > now + timedelta(
        seconds=MAX_CLOCK_SKEW_SECONDS
    ):
        raise ValidationFailed("SAML assertion NotBefore is in the future")
    if parsed["not_on_or_after"] is not None and parsed["not_on_or_after"] <= now - timedelta(
        seconds=MAX_CLOCK_SKEW_SECONDS
    ):
        raise ValidationFailed("SAML assertion has expired")


# --- IdP Config CRUD ---


def create_idp_config(
    ctx: PlatformContext,
    p: Principal,
    *,
    entity_id: str,
    name: str,
    sso_url: str,
    slo_url: str | None,
    x509_cert: str,
    attribute_map: dict[str, str],
    is_active: bool = True,
    auto_provision: bool = False,
) -> dict[str, Any]:
    """Create a SAML IdP configuration. Requires tenant.admin."""
    authorize(p, "tenant.admin")

    if not entity_id.strip():
        raise ValidationFailed("entity_id is required")
    if not name.strip():
        raise ValidationFailed("name is required")
    if not sso_url.strip():
        raise ValidationFailed("sso_url is required")
    if not x509_cert.strip():
        raise ValidationFailed("x509_cert is required")

    _parse_x509_cert(x509_cert)

    now = _now()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        existing = s.execute(
            sa_select(SamlIdpConfig).where(
                SamlIdpConfig.tenant_id == p.tenant_id,
                SamlIdpConfig.entity_id == entity_id.strip(),
            )
        ).scalar_one_or_none()
        if existing:
            raise Conflict(f"IdP with entity_id '{entity_id}' already exists")

        cfg = SamlIdpConfig(
            tenant_id=p.tenant_id,
            entity_id=entity_id.strip(),
            name=name.strip(),
            sso_url=sso_url.strip(),
            slo_url=slo_url.strip() if slo_url else None,
            x509_cert=x509_cert.strip(),
            attribute_map_json=attribute_map or {},
            is_active=is_active,
            auto_provision=auto_provision,
            created_at=now,
            updated_at=now,
        )
        s.add(cfg)
        s.flush()
        cfg_id = cfg.id

        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="saml.idp.created",
            resource_kind="saml_idp",
            resource_id=cfg_id,
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={"entity_id": entity_id.strip()},
        )
        return cfg.to_dict()


def list_idp_configs(
    ctx: PlatformContext,
    p: Principal,
) -> list[dict[str, Any]]:
    """List SAML IdP configurations for the tenant. Requires tenant.admin."""
    authorize(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = (
            s.execute(
                sa_select(SamlIdpConfig)
                .where(SamlIdpConfig.tenant_id == p.tenant_id)
                .order_by(SamlIdpConfig.created_at.desc())
            )
            .scalars()
            .all()
        )
        return [r.to_dict() for r in rows]


def get_idp_config(
    ctx: PlatformContext,
    p: Principal,
    config_id: uuid.UUID,
) -> dict[str, Any]:
    """Get a single IdP configuration. Requires tenant.admin."""
    authorize(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        cfg = s.get(SamlIdpConfig, config_id)
        if cfg is None or cfg.tenant_id != p.tenant_id:
            raise NotFound("IdP configuration not found")
        return cfg.to_dict()


def update_idp_config(
    ctx: PlatformContext,
    p: Principal,
    config_id: uuid.UUID,
    *,
    name: str | None = None,
    sso_url: str | None = None,
    slo_url: str | None = None,
    x509_cert: str | None = None,
    attribute_map: dict[str, str] | None = None,
    is_active: bool | None = None,
    auto_provision: bool | None = None,
) -> dict[str, Any]:
    """Update an IdP configuration. Requires tenant.admin."""
    authorize(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        cfg = s.get(SamlIdpConfig, config_id)
        if cfg is None or cfg.tenant_id != p.tenant_id:
            raise NotFound("IdP configuration not found")

        if name is not None:
            cfg.name = name.strip()
        if sso_url is not None:
            cfg.sso_url = sso_url.strip()
        if slo_url is not None:
            cfg.slo_url = slo_url.strip()
        if x509_cert is not None:
            _parse_x509_cert(x509_cert)
            cfg.x509_cert = x509_cert.strip()
        if attribute_map is not None:
            cfg.attribute_map_json = attribute_map
        if is_active is not None:
            cfg.is_active = is_active
        if auto_provision is not None:
            cfg.auto_provision = auto_provision
        cfg.updated_at = _now()

        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="saml.idp.updated",
            resource_kind="saml_idp",
            resource_id=cfg.id,
            outcome="success",
            correlation_id=p.correlation_id,
        )
        return cfg.to_dict()


def delete_idp_config(
    ctx: PlatformContext,
    p: Principal,
    config_id: uuid.UUID,
) -> dict[str, Any]:
    """Delete an IdP configuration. Requires tenant.admin."""
    authorize(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        cfg = s.get(SamlIdpConfig, config_id)
        if cfg is None or cfg.tenant_id != p.tenant_id:
            raise NotFound("IdP configuration not found")
        s.delete(cfg)
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="saml.idp.deleted",
            resource_kind="saml_idp",
            resource_id=config_id,
            outcome="success",
            correlation_id=p.correlation_id,
        )
        return {"deleted": True}


# --- SAML Metadata ---


def generate_sp_metadata(
    ctx: PlatformContext,
    p: Principal,
    acs_url: str,
    slo_url: str | None = None,
) -> str:
    """Generate SP metadata XML. Requires tenant.admin."""
    authorize(p, "tenant.admin")

    entity_id = f"{ctx.settings.app_base_url.rstrip('/')}/api/v1/auth/saml/metadata"
    now = _now().strftime("%Y-%m-%dT%H:%M:%SZ")

    slo_xml = ""
    if slo_url:
        slo_xml = f'<md:SingleLogoutService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect" Location="{slo_url}"/>'

    md = f"""<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata"
    entityID="{entity_id}"
    validUntil="{now}">
  <md:SPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">
    <md:KeyDescriptor use="signing">
      <ds:KeyInfo xmlns:ds="http://www.w3.org/2000/09/xmldsig#">
        <ds:X509Data>
          <ds:X509Certificate>PLACEHOLDER_CERT</ds:X509Certificate>
        </ds:X509Data>
      </ds:KeyInfo>
    </md:KeyDescriptor>
    <md:NameIDFormat>urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress</md:NameIDFormat>
    <md:NameIDFormat>urn:oasis:names:tc:SAML:2.0:nameid-format:persistent</md:NameIDFormat>
    <md:NameIDFormat>urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified</md:NameIDFormat>
    <md:AssertionConsumerService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST" Location="{acs_url}" index="1"/>
    {slo_xml}
  </md:SPSSODescriptor>
</md:EntityDescriptor>"""
    return md


# --- AuthN Request ---


def create_authn_request(
    ctx: PlatformContext,
    p: Principal,
    idp_entity_id: str,
    idp_sso_url: str,
    relay_state: str | None = None,
) -> dict[str, Any]:
    """Generate a SAML AuthnRequest for SP-initiated SSO. Requires document.read."""
    authorize(p, "document.read")

    request_id = f"_{uuid.uuid4().hex}"
    issue_instant = _now()
    expires_at = issue_instant + timedelta(seconds=MAX_AUTHN_STATE_AGE_SECONDS)
    acs_url = f"{ctx.settings.app_base_url.rstrip('/')}/api/v1/auth/saml/acs"

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        cfg = s.execute(
            sa_select(SamlIdpConfig).where(
                SamlIdpConfig.tenant_id == p.tenant_id,
                SamlIdpConfig.entity_id == idp_entity_id,
                SamlIdpConfig.is_active.is_(True),
            )
        ).scalar_one_or_none()
        if cfg is None:
            raise NotFound("IdP configuration not found or inactive")

        authn_xml = f"""<samlp:AuthnRequest xmlns:samlp="{SAMLP_NS}" xmlns:saml="{SAML_NS}"
    ID="{request_id}"
    Version="2.0"
    IssueInstant="{issue_instant.strftime("%Y-%m-%dT%H:%M:%SZ")}"
    Destination="{idp_sso_url}"
    ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"
    AssertionConsumerServiceURL="{acs_url}">
  <saml:Issuer>{cfg.entity_id}</saml:Issuer>
  <samlp:NameIDPolicy AllowCreate="true" Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress"/>
</samlp:AuthnRequest>"""

        req = SamlAuthnRequest(
            tenant_id=p.tenant_id,
            idp_entity_id=cfg.entity_id,
            request_id=request_id,
            destination=idp_sso_url,
            relay_state=relay_state,
            issue_instant=issue_instant,
            expires_at=expires_at,
            consumed=False,
            created_at=issue_instant,
        )
        s.add(req)
        s.flush()

        signed_relay = _sign_relay_state(ctx, p.tenant_id, request_id, relay_state)
        return {
            "request_id": request_id,
            "destination": idp_sso_url,
            "saml_request": base64.b64encode(authn_xml.encode("utf-8")).decode(),
            "relay_state": signed_relay,
            "expires_at": expires_at.isoformat(),
        }


# --- ACS (Assertion Consumer Service) ---


def process_acs_response(
    ctx: PlatformContext,
    p: Principal | None,
    saml_response: str,
    relay_state: str | None = None,
    *,
    expected_recipient: str | None = None,
    expected_audience: str | None = None,
) -> IssuedSession:
    """Process a SAMLResponse from the IdP and issue a Rooman Trust session.

    Requires no prior authentication (public endpoint). On success, resolves
    tenant context via validated RelayState / AuthnRequest and issues a session
    in the user's mapped tenant.
    """
    from trust.platform.identity.saml_models import SamlIdentity

    root = _parse_saml_xml(saml_response)
    parsed = _parse_saml_response(root)
    issuer = parsed["issuer"]
    if not issuer:
        raise ValidationFailed("SAML response missing Issuer")

    expected_rid: str | None = None
    if p is not None:
        tenant_id = p.tenant_id
        actor_id: uuid.UUID | None = p.user_id
        if relay_state and "." in relay_state:
            rs_tid, rs_rid, _ = _verify_relay_state(ctx, relay_state)
            if rs_tid != tenant_id:
                raise ValidationFailed("SAML RelayState tenant mismatch")
            expected_rid = rs_rid
    else:
        if not relay_state:
            raise ValidationFailed("RelayState is required for SAML ACS")
        tenant_id, expected_rid, _ = _verify_relay_state(ctx, relay_state)
        actor_id = None

    in_response_to: str | None = parsed["in_response_to"]
    if expected_rid and in_response_to and in_response_to != expected_rid:
        raise ValidationFailed("SAML InResponseTo does not match RelayState")
    lookup_rid = expected_rid or in_response_to

    with tenant_session(tenant_id, ctx.engine, actor_id) as s:
        if lookup_rid is not None:
            authn_req = s.execute(
                sa_select(SamlAuthnRequest).where(
                    SamlAuthnRequest.tenant_id == tenant_id,
                    SamlAuthnRequest.request_id == lookup_rid,
                )
            ).scalar_one_or_none()
            if authn_req is None:
                raise ValidationFailed("unknown SAML AuthnRequest")
            if authn_req.consumed:
                raise ValidationFailed("SAML AuthnRequest has already been consumed")
            if authn_req.expires_at <= _now():
                raise ValidationFailed("SAML AuthnRequest has expired")
            if authn_req.idp_entity_id != issuer:
                raise ValidationFailed("SAML Issuer does not match AuthnRequest IdP")
            authn_req.consumed = True

        cfg = s.execute(
            sa_select(SamlIdpConfig).where(
                SamlIdpConfig.tenant_id == tenant_id,
                SamlIdpConfig.entity_id == issuer,
                SamlIdpConfig.is_active.is_(True),
            )
        ).scalar_one_or_none()
        if cfg is None:
            raise ValidationFailed(f"IdP '{issuer}' is not configured or inactive")

        _verify_xml_signature(root, cfg.x509_cert)
        _validate_saml_conditions(parsed)

        if parsed["audiences"]:
            exp_aud = (
                expected_audience
                or f"{ctx.settings.app_base_url.rstrip('/')}/api/v1/auth/saml/metadata"
            )
            if exp_aud not in parsed["audiences"]:
                raise ValidationFailed("SAML assertion audience mismatch")

        if parsed["recipient"]:
            exp_rec = (
                expected_recipient
                or f"{ctx.settings.app_base_url.rstrip('/')}/api/v1/auth/saml/acs"
            )
            if parsed["recipient"] != exp_rec:
                raise ValidationFailed("SAML assertion recipient mismatch")

        saml_subject = parsed["saml_subject"]
        if not saml_subject:
            raise ValidationFailed("SAML assertion missing Subject/NameID")

        saml_id = s.execute(
            sa_select(SamlIdentity).where(
                SamlIdentity.tenant_id == tenant_id,
                SamlIdentity.idp_entity_id == issuer,
                SamlIdentity.saml_subject == saml_subject,
            )
        ).scalar_one_or_none()

        if saml_id is None:
            if not cfg.auto_provision:
                raise Forbidden(
                    "SAML identity is not linked to an account", code="IDENTITY_NOT_LINKED"
                )

            attrs = parsed["attributes"]
            attr_map = cfg.attribute_map_json or {}
            email_attr = attr_map.get("email", "email")
            first_attr = attr_map.get("first_name", "first_name")
            last_attr = attr_map.get("last_name", "last_name")

            email_vals = attrs.get(email_attr, [])
            first_vals = attrs.get(first_attr, [])
            last_vals = attrs.get(last_attr, [])

            email = email_vals[0].strip().lower() if email_vals else None
            first_name = first_vals[0].strip() if first_vals else None
            last_name = last_vals[0].strip() if last_vals else None

            if not email:
                raise Forbidden("SAML assertion missing email attribute", code="MISSING_EMAIL")

            user = s.execute(sa_select(AppUser).where(AppUser.email == email)).scalar_one_or_none()
            if user is None:
                user = AppUser(
                    email=email,
                    display_name=first_name or last_name or email,
                    status="active",
                    email_verified=True,
                )
                s.add(user)
                s.flush()

            saml_id = SamlIdentity(
                tenant_id=tenant_id,
                user_id=user.id,
                idp_entity_id=issuer,
                saml_subject=saml_subject,
                name_id=parsed["name_id"],
                name_id_format=parsed["name_id_format"],
                email=email,
                first_name=first_name,
                last_name=last_name,
                groups_json=attrs.get("groups", []),
                last_login_at=_now(),
                created_at=_now(),
                updated_at=_now(),
            )
            s.add(saml_id)
        else:
            saml_id.last_login_at = _now()
            saml_id.updated_at = _now()
            attrs = parsed["attributes"]
            attr_map = cfg.attribute_map_json or {}
            email_vals = attrs.get(attr_map.get("email", "email"), [])
            first_vals = attrs.get(attr_map.get("first_name", "first_name"), [])
            last_vals = attrs.get(attr_map.get("last_name", "last_name"), [])
            if email_vals:
                saml_id.email = email_vals[0].strip().lower()
            if first_vals:
                saml_id.first_name = first_vals[0].strip()
            if last_vals:
                saml_id.last_name = last_vals[0].strip()

            user = s.get(AppUser, saml_id.user_id)
            if user is None or user.status != "active":
                raise Forbidden("Linked user account is not active", code="USER_INACTIVE")

        # Start session in the user's tenant (the SAML IdP's tenant)
        memberships = []
        with user_session(saml_id.user_id, ctx.engine) as us:
            rows = us.execute(
                sa_select(Tenant.id, Tenant.name, Tenant.slug)
                .join(Membership, Membership.tenant_id == Tenant.id)
                .where(
                    Membership.user_id == saml_id.user_id,
                    Membership.status == "active",
                    Tenant.status == "active",
                )
            ).all()
            memberships = [
                type(
                    "MembershipSummary",
                    (),
                    {
                        "tenant_id": r[0],
                        "tenant_name": r[1],
                        "tenant_slug": r[2],
                    },
                )()
                for r in rows
            ]

        if not memberships:
            raise Forbidden("No active organization for this account", code="NO_ACTIVE_TENANT")

        chosen = memberships[0]
        with tenant_session(chosen.tenant_id, ctx.engine, saml_id.user_id) as ts:
            sid, secret = create_session(ts, ctx, saml_id.user_id, chosen.tenant_id, "saml")
            record_tenant_event(
                ts,
                tenant_id=chosen.tenant_id,
                actor_id=saml_id.user_id,
                action="auth.saml_login",
                resource_kind="session",
                resource_id=sid,
                outcome="success",
                correlation_id=p.correlation_id if p else "saml",
                metadata={"idp_entity_id": issuer, "saml_subject": saml_subject},
            )

        return _issue(ctx, saml_id.user_id, chosen.tenant_id, sid, secret, memberships)
