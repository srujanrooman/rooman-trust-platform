import socket

import pytest

from trust.shared.files import ClamAvScanner, MalwareScannerUnavailable, scanner_for
from trust.shared.settings import Settings


class FakeConnection:
    def __init__(self, response: bytes) -> None:
        self.response = response
        self.sent = bytearray()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def settimeout(self, _timeout: float) -> None:
        pass

    def sendall(self, data: bytes) -> None:
        self.sent.extend(data)

    def recv(self, _size: int) -> bytes:
        response, self.response = self.response, b""
        return response


@pytest.mark.parametrize(
    ("response", "clean"),
    [(b"stream: OK\0", True), (b"stream: Eicar-Test-Signature FOUND\0", False)],
)
def test_clamav_stream_verdict(monkeypatch, response: bytes, clean: bool) -> None:
    connection = FakeConnection(response)
    monkeypatch.setattr(socket, "create_connection", lambda *_args, **_kw: connection)
    verdict = ClamAvScanner("clamav.internal").scan(b"hello", "text/plain")
    assert verdict.clean is clean
    assert connection.sent == b"zINSTREAM\0\0\0\0\x05hello\0\0\0\0"


def test_clamav_rejects_invalid_or_unavailable_verdict(monkeypatch) -> None:
    monkeypatch.setattr(
        socket, "create_connection", lambda *_args, **_kw: FakeConnection(b"error\0")
    )
    with pytest.raises(MalwareScannerUnavailable):
        ClamAvScanner("clamav.internal").scan(b"hello", "text/plain")
    monkeypatch.setattr(
        socket, "create_connection", lambda *_args, **_kw: (_ for _ in ()).throw(OSError())
    )
    with pytest.raises(MalwareScannerUnavailable):
        ClamAvScanner("clamav.internal").scan(b"hello", "text/plain")


def test_clamav_is_selected_by_configuration() -> None:
    settings = Settings(_env_file=None, malware_scanner="clamav", clamav_host="clamav.internal")
    assert isinstance(scanner_for(settings), ClamAvScanner)
