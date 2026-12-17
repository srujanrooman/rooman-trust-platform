"""Unit tests for organization signup email OTP verification."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from trust.platform.identity import service
from trust.platform.identity.models import AppUser, EmailVerificationToken
from trust.shared.errors import ValidationFailed


def test_send_and_verify_email_otp() -> None:
    user = AppUser(
        id=uuid.uuid4(),
        email="founder@rooman.com",
        display_name="Founder",
        email_verified=False,
    )
    sent: list[Any] = []
    added: list[Any] = []
    ctx = MagicMock()
    ctx.mailer.send.side_effect = sent.append
    session = MagicMock()
    session.add.side_effect = added.append

    service.send_verification_otp(ctx, session, user)
    assert len(sent) == 1
    assert sent[0].to == "founder@rooman.com"
    assert "OTP" in sent[0].body
    otp = sent[0].body.split("OTP is: ")[1].split("\n")[0].strip()
    assert len(otp) == 6 and otp.isdigit()
    assert len(added) == 1
    token_row: EmailVerificationToken = added[0]

    @contextmanager
    def fake_us(*_a: Any, **_kw: Any) -> Any:
        yield session

    session.execute.return_value.scalar_one_or_none.side_effect = [user, token_row]
    with patch("trust.platform.identity.service.unscoped_session", side_effect=fake_us):
        service.verify_email_otp(ctx, "founder@rooman.com", otp)
    assert user.email_verified is True
    assert token_row.used_at is not None


def test_verify_email_otp_rejects_expired_or_invalid() -> None:
    user = AppUser(
        id=uuid.uuid4(),
        email="founder@rooman.com",
        display_name="Founder",
        email_verified=False,
    )
    expired = EmailVerificationToken(
        user_id=user.id,
        token_hash=service.sha256_hex("founder@rooman.com:123456"),
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    session = MagicMock()
    session.execute.return_value.scalar_one_or_none.side_effect = [user, expired]

    @contextmanager
    def fake_us(*_a: Any, **_kw: Any) -> Any:
        yield session

    with (
        patch("trust.platform.identity.service.unscoped_session", side_effect=fake_us),
        pytest.raises(ValidationFailed, match="OTP"),
    ):
        service.verify_email_otp(MagicMock(), "founder@rooman.com", "123456")
