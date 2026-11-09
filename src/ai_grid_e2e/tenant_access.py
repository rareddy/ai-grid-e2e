"""Resolve and open end-user access without CLI arguments or prompts."""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, NotRequired, TypedDict, cast
from urllib.parse import urlsplit

from ai_grid_e2e.browser_login import login_origin
from ai_grid_e2e.cluster_discovery import base_url, tenant_gateway
from ai_grid_e2e.environment import Environment
from ai_grid_e2e.errors import ConfigError
from ai_grid_e2e.tenant import TenantAPI
from ai_grid_e2e.tenant_connection import user_connection


@dataclass(frozen=True)
class TenantOverrides:
    """Explicit selections and credential references; never password/token values."""

    url: str | None = None
    ca_file: str | None = None
    identity: str | None = None
    session: str | None = None
    username: str | None = None
    password_env: str | None = None
    login_origin: str | None = None
    login_idp: str | None = None
    browser: str | None = None
    user_token_env: str | None = None
    discovery_context: str | None = None
    headed: bool = False
    ephemeral: bool = False
    insecure: bool = False
    login_timeout: int = 300


class TenantTarget(TypedDict):
    """Resolved connection mapping consumed by the shared session transport."""

    url: str
    environment_scope: str
    session: str
    ephemeral: bool
    headed: bool
    insecure: bool
    login_timeout: int
    ca_file: NotRequired[str]
    username: NotRequired[str]
    password_env: NotRequired[str | None]
    login_origin: NotRequired[str]
    login_idp: NotRequired[str | None]
    browser: NotRequired[str]
    user_token_env: NotRequired[str]
    discovery_context: NotRequired[str]
    protections: NotRequired[dict[str, tuple[str, ...]]]
    password_input: NotRequired[Any]
    manual_login: NotRequired[bool]


def resolve_tenant(
    environment: Environment | None,
    overrides: TenantOverrides | None = None,
    *,
    read_routes: Callable[[list[str], str], str] | None = None,
) -> TenantTarget:
    """Resolve shared tenant defaults; discovery reads public routing only.

    The identity selects configured credentials independently of session lifetime.
    Tests can therefore select an identity and use a fresh ephemeral connection.
    Optional route reads are injectable for offline resolution checks.
    """
    target = overrides or TenantOverrides()
    config = dict(environment.tenant) if environment else {}
    identities = config.pop("identities", {})
    selection = target.identity or target.session or "default"
    if target.identity and selection not in identities:
        raise ConfigError("Select a configured tenant identity from tenant.identities.")
    if (target.identity or target.session) and target.user_token_env:
        raise ConfigError("Select a browser identity/session or tenant.user-token-env, not both.")
    if target.identity or target.session:
        config.pop("user_token_env", None)
    identity = identities.get(selection, {})
    username, password_env = target.username, target.password_env
    origin, idp = target.login_origin, target.login_idp
    if identity and not (username or password_env or target.user_token_env):
        username, password_env = identity["username"], identity["password_env"]
        origin = origin or identity.get("login_origin")
        idp = idp or identity.get("login_idp")
    if username or password_env:
        if not username or not (password_env or config.get("password_input")):
            raise ConfigError("Automatic login requires username and password reference together.")
        if target.user_token_env:
            raise ConfigError("Select username/password or tenant.user-token-env, not both.")
        config.pop("user_token_env", None)
        origin = origin or config.get("login_origin")
        if not origin:
            raise ConfigError(
                "Set tenant.login-origin to the trusted Keycloak origin.",
                field="tenant.login-origin",
            )
        config.update(
            username=username,
            password_env=password_env,
            login_origin=login_origin(origin),
            login_idp=idp,
        )
    elif idp or target.headed:
        raise ConfigError("login_idp and headed require username/password login.")
    for name in ("url", "ca_file", "browser", "user_token_env", "discovery_context"):
        value = getattr(target, name)
        if value is not None:
            config[name] = value
    if config.get("browser", "chromium") not in ("chrome", "chromium"):
        raise ConfigError("Tenant browser must be chrome or chromium.")
    if not config.get("url") and config.get("discovery_context"):
        config["url"] = tenant_gateway(config["discovery_context"], read_routes=read_routes)
    if not config.get("url"):
        raise ConfigError(
            "Provide tenant.url in the environment configuration.", field="tenant.url"
        )
    config["url"] = base_url(config["url"])
    if urlsplit(config["url"]).path:
        raise ConfigError("Tenant URL must be an HTTPS origin without a path.")
    if type(target.login_timeout) is not int or target.login_timeout <= 0:
        raise ConfigError(
            "login_timeout must be a positive number of seconds.", field="tenant.login-timeout"
        )
    environment_scope = json.dumps(
        [
            str(environment.source) if environment and environment.source else None,
            environment.selected_context if environment else None,
        ]
    )
    config.update(
        environment_scope=environment_scope,
        session=target.session or selection,
        ephemeral=target.ephemeral,
        headed=target.headed,
        insecure=target.insecure,
        login_timeout=target.login_timeout,
    )
    if environment is not None:
        config["protections"] = dict(environment.protected)
    return cast(TenantTarget, config)


@contextmanager
def open_tenant(
    environment: Environment | None, overrides: TenantOverrides | None = None
) -> Iterator[TenantAPI]:
    """Open the existing shared user transport with the resolved policy and identity."""

    with user_connection(dict(resolve_tenant(environment, overrides)), interactive=False) as api:
        yield api
