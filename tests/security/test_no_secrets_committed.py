import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "check_no_secrets", ROOT / "scripts/check_no_secrets.py"
    )
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


@pytest.mark.security
def test_no_secrets_in_repository_files() -> None:
    assert _load().scan(ROOT) == []


@pytest.mark.security
def test_env_file_is_gitignored() -> None:
    assert ".env" in (ROOT / ".gitignore").read_text().splitlines()
