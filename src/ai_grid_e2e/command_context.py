"""Read-only parsed selections plus one invocation's typed, resolved connections.

No resolver rewrites argparse inputs. Replacement values hold interactive choices;
connection state is private to the invocation and survives those replacements.
"""

import argparse
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ai_grid_e2e.directory_access import DirectoryTarget
    from ai_grid_e2e.environment import Environment
    from ai_grid_e2e.errors import AgError
    from ai_grid_e2e.provider_access import ProviderTarget
    from ai_grid_e2e.tenant_target import TenantTarget


@dataclass
class CommandContext:
    environment: "Environment | None" = None
    environment_loaded: bool = False
    provider_target: "ProviderTarget | None" = None
    directory_target: "DirectoryTarget | None" = None
    tenant_target: "TenantTarget | None" = None
    original_kubeconfig: str | Path | None = None
    command_error: "AgError | None" = None
    response_metadata: dict[str, Any] | None = None


@dataclass(frozen=True, repr=False)
class Invocation(argparse.Namespace):
    """Immutable option snapshot. Targets remain typed, independently resolved values."""

    options: Mapping[str, Any] = field(repr=False)
    state: CommandContext = field(repr=False)

    def __getattr__(self, name: str) -> Any:
        if name == "command_context":
            return self.state
        if name == "environment_context" and self.state.environment is not None:
            return self.state.environment.selected_context
        provider = self.state.provider_target
        if provider is not None and name.startswith("provider_"):
            key = name.removeprefix("provider_")
            if hasattr(provider, key):
                return getattr(provider, key)
        directory = self.state.directory_target
        if directory is not None and name in directory.__dataclass_fields__:
            return getattr(directory, name)
        tenant = self.state.tenant_target
        if tenant is not None and name in (
            "session",
            "username",
            "password_env",
            "login_origin",
            "login_idp",
            "browser",
        ):
            return tenant.get(name)
        if name in self.options:
            return self.options[name]
        raise AttributeError(name)

    def __repr__(self) -> str:
        return "Invocation(<private selections>)"

    def with_options(self, **values: Any) -> "Invocation":
        selections = {**self.options, **values}
        options = MappingProxyType(
            {
                key: tuple(value) if isinstance(value, list) else value
                for key, value in selections.items()
            }
        )
        # A changed selection gets fresh resolution state. Resource-only choices
        # retain connections and temporary kubeconfig ownership for this invocation.
        state = self.state
        if set(values) & {"environment", "environment_context", "kubeconfig", "context", "cluster"}:
            state = CommandContext(original_kubeconfig=selections.get("kubeconfig"))
        elif any(key.startswith("provider_") for key in values):
            state = replace(state, provider_target=None)
        elif set(values) & {
            "url",
            "namespace",
            "route",
            "ca_file",
            "shared_realm",
            "token_env",
            "client_id",
            "client_secret_env",
            "admin_user_env",
            "admin_password_env",
        }:
            state = replace(state, directory_target=None)
        elif set(values) & {
            "tenant_url",
            "tenant_ca_file",
            "session",
            "username",
            "password_env",
            "login_origin",
            "login_idp",
            "browser",
            "headed",
            "insecure",
            "user_token_env",
        }:
            if state.tenant_target is not None:
                state = replace(state, tenant_target=None)
        return replace(self, options=options, state=state)

    def replay_flags(self, persona: str) -> list[str]:
        """Connection selections only: credential references, never credential values."""
        names = {
            "provider": (
                "provider_context",
                "provider_url",
                "provider_namespace",
                "provider_route",
                "provider_ca_file",
                "provider_token_env",
                "provider_identity",
            ),
            "directory": (
                "url",
                "context",
                "namespace",
                "route",
                "deployment",
                "ca_file",
                "token_env",
                "client_id",
                "client_secret_env",
                "admin_user_env",
                "admin_password_env",
                "admin_secret",
                "auth_realm",
            ),
            "tenant": (
                "tenant_ca_file",
                "user_token_env",
                "login_timeout",
                "session",
                "username",
                "password_env",
                "login_origin",
                "login_idp",
                "browser",
            ),
        }[persona]
        if persona == "tenant" and self.options.get("verb") != "login":
            # Only ag login accepts sign-in options; other tenant commands reuse a session.
            names = ("tenant_ca_file", "user_token_env", "session")
        values = dict(self.options)
        if self.state.environment is not None:
            values["environment_context"] = self.state.environment.selected_context
        if persona == "provider" and self.state.provider_target is not None:
            provider = self.state.provider_target
            values.update(
                provider_context=provider.context,
                provider_url=provider.url,
                provider_namespace=provider.namespace,
                provider_route=provider.route,
                provider_ca_file=provider.ca_file,
                provider_token_env=provider.token_env,
                provider_identity=provider.identity,
            )
        elif persona == "directory" and self.state.directory_target is not None:
            directory = self.state.directory_target
            values.update(
                url=directory.url,
                context=directory.context,
                namespace=directory.namespace,
                route=directory.route,
                deployment=directory.deployment,
                ca_file=directory.ca_file,
                token_env=directory.token_env,
                client_id=directory.client_id,
                client_secret_env=directory.client_secret_env,
                admin_user_env=directory.admin_user_env,
                admin_password_env=directory.admin_password_env,
                admin_secret=directory.admin_secret,
                auth_realm=directory.auth_realm,
            )
        elif persona == "tenant" and self.state.tenant_target is not None:
            tenant = self.state.tenant_target
            values.update(
                session=tenant["session"],
                username=tenant.get("username"),
                password_env=tenant.get("password_env"),
                login_origin=tenant.get("login_origin"),
                login_idp=tenant.get("login_idp"),
                browser=tenant.get("browser"),
            )
        result = []
        for name in ("environment", "environment_context", *names):
            value = values.get(name)
            if value is not None:
                result += ["--" + name.replace("_", "-"), str(value)]
        if persona != "tenant" and self.state.original_kubeconfig:
            result += [
                "--kubeconfig",
                str(Path(self.state.original_kubeconfig).expanduser().resolve()),
            ]
        if persona == "tenant":
            for name in ("interactive", "headed", "insecure"):
                if name == "headed" and self.options.get("verb") != "login":
                    continue
                if values.get(name, False):
                    result += ["--" + name.replace("_", "-")]
        return result


def invocation(args: argparse.Namespace) -> Invocation:
    if isinstance(args, Invocation):
        return args
    # Copy list selections too, so callers cannot mutate a parsed flag list in place.
    values: dict[str, Any] = {
        k: tuple(v) if isinstance(v, list) else v for k, v in vars(args).items()
    }
    return Invocation(
        MappingProxyType(values),
        CommandContext(original_kubeconfig=values.get("kubeconfig")),
    )


def command_context(args: argparse.Namespace) -> CommandContext:
    return invocation(args).state
