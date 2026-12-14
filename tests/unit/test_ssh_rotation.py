from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from trust.modules.vault.credentials import rotate_ssh_key_on_host
from trust.shared.errors import ValidationFailed


def _sample_pem() -> str:
    priv = ed25519.Ed25519PrivateKey.generate()
    return priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.OpenSSH,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")


def test_ssh_rotation_requires_known_hosts_and_valid_target() -> None:
    pem = _sample_pem()
    with pytest.raises(ValidationFailed, match="ssh_target"):
        rotate_ssh_key_on_host(
            ssh_target="http://bad", old_private_key_pem=pem, known_hosts_data="h ssh-ed25519 A"
        )
    with pytest.raises(ValidationFailed, match="known_hosts_data"):
        rotate_ssh_key_on_host(
            ssh_target="ssh://ops@127.0.0.1:2222", old_private_key_pem=pem, known_hosts_data=" "
        )


def test_ssh_rotation_full_flow_and_rollback() -> None:
    pem = _sample_pem()
    calls: list[tuple[str, str]] = []

    def fake_run(**kwargs):  # type: ignore[no-untyped-def]
        calls.append((kwargs["key_path"].name, kwargs["remote_cmd"]))
        return "OK"

    with patch("trust.modules.vault.credentials._run_ssh_command", side_effect=fake_run):
        new_pem = rotate_ssh_key_on_host(
            ssh_target="ssh://ops@127.0.0.1:2222",
            old_private_key_pem=pem,
            known_hosts_data="[127.0.0.1]:2222 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMock",
        )
    assert new_pem != pem
    assert [c[0] for c in calls] == ["old_key", "old_key", "new_key", "new_key"]

    rb_calls: list[tuple[str, str]] = []

    def fake_run_fail_new(**kwargs):  # type: ignore[no-untyped-def]
        rb_calls.append((kwargs["key_path"].name, kwargs["remote_cmd"]))
        if kwargs["key_path"].name == "new_key":
            raise ValidationFailed("new key auth denied")
        return "OK"

    with (
        patch("trust.modules.vault.credentials._run_ssh_command", side_effect=fake_run_fail_new),
        pytest.raises(ValidationFailed, match="new key auth denied"),
    ):
        rotate_ssh_key_on_host(
            ssh_target="ssh://ops@127.0.0.1:2222",
            old_private_key_pem=pem,
            known_hosts_data="[127.0.0.1]:2222 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMock",
        )
    # Must verify old_key -> install -> fail new_key -> rollback with old_key
    assert [c[0] for c in rb_calls] == ["old_key", "old_key", "new_key", "old_key"]
    assert "grep -vxF" in rb_calls[-1][1]
