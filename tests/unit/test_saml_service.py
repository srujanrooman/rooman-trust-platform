"""Unit tests for the SAML 2.0 service."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from xml.etree import ElementTree as ET

import pytest
from trust.platform.identity.saml_service import (
    _b64decode,
    _parse_saml_response,
    _validate_saml_conditions,
    _verify_xml_signature,
)
from trust.shared.errors import ValidationFailed


class FakePrincipal:
    def __init__(self, user_id: str = "user-1", tenant_id: str = "tenant-1") -> None:
        self.user_id = user_id
        self.tenant_id = tenant_id


def test_b64decode() -> None:
    encoded = base64.b64encode(b"hello").decode()
    result = _b64decode(encoded)
    assert result == b"hello"


def test_parse_saml_response_missing_assertion() -> None:
    root = ET.fromstring("<Response xmlns='urn:oasis:names:tc:SAML:2.0:protocol'></Response>")
    with pytest.raises(ValidationFailed):
        _parse_saml_response(root)


def test_parse_saml_response_valid() -> None:
    saml_xml = """<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"
    xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"
    Version="2.0" IssueInstant="2026-01-01T00:00:00Z"
    Destination="https://example.com/acs" ID="_abc123">
  <saml:Issuer>https://idp.example.com</saml:Issuer>
  <saml:Assertion xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"
    Version="2.0" ID="_assertion1" IssueInstant="2026-01-01T00:00:00Z">
    <saml:Subject>
      <saml:NameID Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress">user@example.com</saml:NameID>
    </saml:Subject>
    <saml:Conditions NotBefore="2026-01-01T00:00:00Z" NotOnOrAfter="2026-01-02T00:00:00Z"/>
    <saml:AuthnStatement AuthnInstant="2026-01-01T00:00:00Z">
      <saml:AuthnContext>
        <saml:AuthnContextClassRef>urn:oasis:names:tc:SAML:2.0:ac:classes:Password</saml:AuthnContextClassRef>
      </saml:AuthnContext>
    </saml:AuthnStatement>
    <saml:AttributeStatement>
      <saml:Attribute Name="email">
        <saml:AttributeValue>user@example.com</saml:AttributeValue>
      </saml:Attribute>
      <saml:Attribute Name="first_name">
        <saml:AttributeValue>John</saml:AttributeValue>
      </saml:Attribute>
    </saml:AttributeStatement>
  </saml:Assertion>
</samlp:Response>"""
    root = ET.fromstring(saml_xml)
    parsed = _parse_saml_response(root)
    assert parsed["issuer"] == "https://idp.example.com"
    assert parsed["saml_subject"] == "user@example.com"
    assert parsed["name_id"] == "user@example.com"
    assert parsed["name_id_format"] == "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress"
    assert parsed["attributes"]["email"] == ["user@example.com"]
    assert parsed["attributes"]["first_name"] == ["John"]
    assert parsed["not_before"] is not None
    assert parsed["not_on_or_after"] is not None


def test_validate_saml_conditions_valid() -> None:
    now = datetime.now(UTC)
    parsed = {
        "not_before": now,
        "not_on_or_after": now,
    }
    # Should not raise
    _validate_saml_conditions(parsed)


def test_validate_saml_conditions_expired() -> None:
    now = datetime.now(UTC)
    parsed = {
        "not_before": now - timedelta(days=1),
        "not_on_or_after": now - timedelta(hours=1),
    }
    with pytest.raises(ValidationFailed):
        _validate_saml_conditions(parsed)


def test_validate_saml_conditions_future() -> None:
    now = datetime.now(UTC)
    parsed = {
        "not_before": now + timedelta(hours=1),
        "not_on_or_after": now + timedelta(days=1),
    }
    with pytest.raises(ValidationFailed):
        _validate_saml_conditions(parsed)


def test_verify_xml_signature_missing_signature() -> None:
    root = ET.fromstring(
        "<Response xmlns='urn:oasis:names:tc:SAML:2.0:protocol'><Assertion/></Response>"
    )
    with pytest.raises(ValidationFailed):
        _verify_xml_signature(root, "-----BEGIN CERTIFICATE-----\nMIIB...\n-----END CERTIFICATE-----")


def test_verify_xml_signature_invalid_cert() -> None:
    root = ET.fromstring(
        "<Response xmlns='urn:oasis:names:tc:SAML:2.0:protocol'><Assertion/>"
        "<Signature xmlns='http://www.w3.org/2000/09/xmldsig#'>"
        "<SignatureValue>dGVzdA==</SignatureValue></Signature></Response>"
    )
    with pytest.raises(ValidationFailed):
        _verify_xml_signature(root, "not-a-real-cert")
