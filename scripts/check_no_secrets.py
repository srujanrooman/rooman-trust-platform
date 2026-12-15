"""Lightweight tracked-file secret check (defence in depth; CI also runs gitleaks).

Fails if a git-tracked file looks like it holds a real credential, or if .env is tracked.
Placeholders containing 'change-me' and obvious test values are allowed.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

PATTERNS = {
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |)PRIVATE KEY-----"),
    "aws access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "bearer literal": re.compile(r"Bearer\s+eyJ[A-Za-z0-9_-]{20,}"),
    "url credentials": re.compile(
        r"://[^:/@\s]+:(?!change-me|\$|\{|\*|realpw|pw@|hunter2|<)([^@\s]{6,})@"
    ),
}
SKIP_SUFFIX = {".png", ".ico", ".lock", ".svg"}
SELF = "scripts/check_no_secrets.py"
ALLOW_FILES = {SELF, "tests/unit/test_logging_redaction.py"}


def tracked_files(root: Path) -> list[str]:
    out = subprocess.run(  # noqa: S603
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [f for f in out.splitlines() if f]


def scan(root: Path) -> list[str]:
    problems: list[str] = []
    for rel in tracked_files(root):
        if rel in ALLOW_FILES or Path(rel).suffix in SKIP_SUFFIX:
            continue
        if Path(rel).name == ".env":
            problems.append(f"{rel}: .env must never be committed")
            continue
        p = root / rel
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for name, rx in PATTERNS.items():
            if rx.search(text):
                problems.append(f"{rel}: possible {name}")
    return problems


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    problems = scan(root)
    for p in problems:
        print(p)
    print("secret check:", "FAILED" if problems else "ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
