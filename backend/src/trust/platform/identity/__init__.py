"""Identity integration points (Step 13 implements OIDC validation and federation)."""

from trust.platform.identity.auth import AuthenticationNotConfigured, Principal, get_principal

__all__ = ["AuthenticationNotConfigured", "Principal", "get_principal"]
