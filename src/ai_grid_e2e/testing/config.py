"""Scenario inputs reference the shared environment rather than copying credentials."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ai_grid_e2e.environment import load_environment
from ai_grid_e2e.errors import ConfigError
from ai_grid_e2e.tenant_access import TenantOverrides, resolve_tenant


@dataclass(frozen=True)
class TenantSmokeConfig:
    environment: Path
    environment_context: str | None
    identity: str
    expected_subject: str
    model: str
    model_search_name: str
    subscription: str
    notes: str

    @classmethod
    def load(cls, path: Path) -> "TenantSmokeConfig":
        try:
            value = yaml.safe_load(path.read_text())
        except (OSError, ValueError, yaml.YAMLError):
            raise ConfigError(
                "Cannot read smoke configuration; copy examples/tenant-smoke.example.yaml "
                "to .config/tenant-smoke.yaml and edit its inputs."
            ) from None
        required = {"environment", "identity", "expected-subject", "model", "subscription"}
        allowed = required | {"environment-context", "notes", "model-search-name"}
        if (
            not isinstance(value, dict)
            or not required <= value.keys()
            or value.keys() - allowed
            or any(not isinstance(v, str) or not v.strip() for v in value.values())
        ):
            raise ConfigError(
                "Smoke configuration requires environment, identity, expected-subject, "
                "model and subscription strings; optional environment-context, model-search-name "
                "and notes."
            )
        return cls(
            environment=(path.resolve().parent / value["environment"]).resolve(),
            environment_context=value.get("environment-context"),
            identity=value["identity"],
            expected_subject=value["expected-subject"],
            model=value["model"],
            model_search_name=value.get("model-search-name") or value["model"],
            subscription=value["subscription"],
            notes=value.get("notes", ""),
        )

    def connection_settings(self) -> dict[str, Any]:
        """Reuse the CLI-independent resolver and existing shared login implementation."""
        environment = load_environment(self.environment, self.environment_context)
        if self.identity not in environment.tenant.get("identities", {}):
            raise ConfigError("Add the smoke identity to tenant.identities in the shared config.")
        config = resolve_tenant(
            environment, TenantOverrides(identity=self.identity, ephemeral=True)
        )
        if not os.environ.get(config.get("password_env") or ""):
            raise ConfigError("Set the smoke identity's configured password environment variable.")
        return dict(config)
