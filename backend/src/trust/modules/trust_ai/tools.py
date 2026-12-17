"""Typed tool registry for AI action plans.

Tools are registered by the composition layer (``trust.api.ai_tools``) so that ``trust_ai``
never imports business modules. The registry refuses anything that must stay human-only:
tier 4/5 actions (approve, delete, disclose, reveal) can never become an AI plan step.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from trust.platform.authorization.policy import HUMAN_ONLY, Principal
from trust.platform.context import PlatformContext

MIN_TIER = 2  # prepare
MAX_TIER = 3  # bounded, reversible execution

Handler = Callable[[PlatformContext, Principal, BaseModel], dict[str, Any]]
Verifier = Callable[[PlatformContext, Principal, BaseModel, dict[str, Any]], bool]


@dataclass(frozen=True)
class ToolDef:
    key: str
    description: str
    tier: int
    permission: str
    args_model: type[BaseModel]
    handler: Handler
    verify: Verifier


class ToolRegistryError(ValueError):
    pass


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolDef] = {}

    def register(self, tool: ToolDef) -> None:
        if tool.key in self._tools:
            raise ToolRegistryError(f"duplicate tool '{tool.key}'")
        if not (MIN_TIER <= tool.tier <= MAX_TIER):
            raise ToolRegistryError(
                f"tool '{tool.key}' tier {tool.tier} is not allowed for AI plans "
                f"(only tiers {MIN_TIER}-{MAX_TIER}; higher tiers are human-only)"
            )
        if tool.permission in HUMAN_ONLY:
            raise ToolRegistryError(f"tool '{tool.key}' requires a human-only permission")
        self._tools[tool.key] = tool

    def get(self, key: str) -> ToolDef | None:
        return self._tools.get(key)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "key": t.key,
                "description": t.description,
                "tier": t.tier,
                "permission": t.permission,
                "args_schema": t.args_model.model_json_schema(),
            }
            for t in sorted(self._tools.values(), key=lambda x: x.key)
        ]
