"""Forms module constants, status sets, and validation patterns."""

from __future__ import annotations

import re

FORM_AUDIENCES = frozenset({"internal", "external", "both"})
FORM_STATUSES = frozenset({"draft", "published", "archived"})
EXTERNAL_AUDIENCES = frozenset({"external", "both"})
SUBMISSION_STATUSES = frozenset(
    {"draft", "submitted", "returned_for_changes", "accepted", "rejected"}
)
FORM_KEY_RE = re.compile(r"^[a-z][a-z0-9_-]{1,79}$")
