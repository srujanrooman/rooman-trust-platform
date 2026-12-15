import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from trust.api.app import create_app
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_principal
from trust.shared.settings import Settings


def _pem() -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.fixture
def client() -> TestClient:
    app = create_app(Settings(_env_file=None))

    @app.get("/_protected")
    def protected(p: Principal = Depends(get_principal)) -> dict[str, str]:
        return {"user": str(p.user_id)}

    return TestClient(app)


def test_liveness_ok_without_dependencies(client: TestClient) -> None:
    r = client.get("/health/live")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_readiness_reports_503_when_database_down(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("trust.api.health.check_database", lambda *_a, **_k: False)
    r = client.get("/health/ready")
    assert r.status_code == 503 and r.json()["checks"]["database"] is False


def test_readiness_ok_when_database_up(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("trust.api.health.check_database", lambda *_a, **_k: True)
    assert client.get("/health/ready").status_code == 200


def test_security_headers_and_correlation_id(client: TestClient) -> None:
    r = client.get("/api/v1/meta", headers={"X-Correlation-Id": "abc12345"})
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Correlation-Id"] == "abc12345"
    assert "default-src 'none'" in r.headers["Content-Security-Policy"]
    assert "Strict-Transport-Security" not in r.headers  # development


def test_openapi_docs_available_in_development(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_docs_disabled_in_production() -> None:
    prod = Settings(
        _env_file=None,
        env="production",
        database_url="postgresql+psycopg://u:pw@db/t",
        migration_database_url="postgresql+psycopg://o:pw@db/t",
        rabbitmq_url="amqp://u:pw@mq/",
        s3_secret_key="real",
        cors_origins="https://x.example.com",
        allowed_hosts="x.example.com,testserver",
        app_base_url="https://x.example.com",
        jwt_private_key_pem=_pem(),
        vault_kms_provider="hashicorp_transit",
        vault_kms_key_id="kms-key-prod-1",
        vault_transit_addr="https://vault.internal:8200",
        require_email_verification=True,
        cookie_secure=True,
        hash_pepper="real-pepper-value",
        signature_webhook_secret="real-webhook-secret",
        malware_scanner="clamav",
        clamav_host="clamav.internal",
        mailer_backend="smtp",
        smtp_host="smtp.internal",
        smtp_from_address="noreply@x.example.com",
    )
    c = TestClient(create_app(prod))
    assert c.get("/docs").status_code == 404
    assert "Strict-Transport-Security" in c.get("/health/live").headers


def test_trusted_host_middleware_blocks_unknown_host() -> None:
    s = Settings(_env_file=None, allowed_hosts="api.rooman-trust.example.com")
    c = TestClient(create_app(s))
    assert c.get("/health/live", headers={"Host": "evil.example.com"}).status_code == 400
    assert (
        c.get("/health/live", headers={"Host": "api.rooman-trust.example.com"}).status_code == 200
    )


def test_oversized_request_rejected(client: TestClient) -> None:
    r = client.post("/api/v1/meta", content=b"x", headers={"content-length": "999999999"})
    assert r.status_code == 413


def test_protected_route_fails_closed_without_auth(client: TestClient) -> None:
    r = client.get("/_protected")
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "Bearer"


def test_cors_rejects_unlisted_origin(client: TestClient) -> None:
    r = client.get("/api/v1/meta", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_cors_allows_configured_origin(client: TestClient) -> None:
    r = client.get("/api/v1/meta", headers={"Origin": "http://localhost:5173"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_prometheus_metrics_endpoint_reports_counts(client: TestClient) -> None:
    client.get("/health/live")
    r = client.get("/metrics")
    assert r.status_code == 200
    assert "trust_up 1" in r.text
    assert "trust_http_requests_total 1" in r.text
