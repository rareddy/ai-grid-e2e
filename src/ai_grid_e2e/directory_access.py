"""Keycloak placement and authentication for library callers and CLI adapters."""

import os
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, fields, replace
from typing import Any

from ai_grid_e2e.cluster_discovery import ClusterAccess, verify_route
from ai_grid_e2e.connections import http_client, tls_context
from ai_grid_e2e.environment import Environment, cluster_access
from ai_grid_e2e.errors import AuthenticationRequired, ConfigError
from ai_grid_e2e.keycloak import discovery
from ai_grid_e2e.keycloak.target import Target, find_targets
from ai_grid_e2e.keycloak.transport import Keycloak, ReadOnlyKeycloak, base_url
from ai_grid_e2e.policy import protection_scope


@dataclass(frozen=True)
class DirectoryOverrides:
    """Target selection and credential references, without secret values."""

    context: str | None = None
    cluster: str | None = None
    url: str | None = None
    namespace: str | None = None
    route: str | None = None
    shared_realm: str | None = None
    admin_secret: str | None = None
    deployment: str | None = None
    ca_file: str | None = None
    auth_realm: str = "master"
    token_env: str = "AI_GRID_KEYCLOAK_TOKEN"
    client_id: str | None = None
    client_secret_env: str = "AI_GRID_KEYCLOAK_CLIENT_SECRET"
    admin_user_env: str = "AI_GRID_KEYCLOAK_ADMIN_USER"
    admin_password_env: str = "AI_GRID_KEYCLOAK_ADMIN_PASSWORD"


@dataclass(frozen=True)
class DirectoryTarget(DirectoryOverrides):
    namespace: str = "maas-db"
    route: str = "keycloak"
    shared_realm: str = "saas"
    admin_secret: str = "keycloak-secrets"
    deployment: str = "keycloak"
    # Verified access to the hosting context, when ``context`` is set.
    access: ClusterAccess | None = field(default=None, repr=False, compare=False)


class DirectorySelectionRequired(ConfigError):
    def __init__(self, targets: list[Target]) -> None:
        message = (
            "Multiple Keycloak Routes found; select keycloak.cluster and namespace/route."
            if targets
            else "Configure a Keycloak hosting context or URL."
        )
        super().__init__(message, field="keycloak.target")
        self.targets = targets


class DirectoryCredentialsRequired(AuthenticationRequired):
    pass


def resolve_directory(
    environment: Environment | None, overrides: DirectoryOverrides
) -> DirectoryTarget:
    """Resolve without mutating inputs. Selection errors carry candidates; the CLI
    alone implements prompts. A hosting context must be listed in the environment.
    """
    if isinstance(overrides, DirectoryTarget):
        return overrides
    configured = environment.keycloak if environment else {}
    target = overrides
    namespace = target.namespace or configured.get("namespace")
    route = target.route or configured.get("route")
    if target.cluster and (not environment or target.context or target.url):
        raise ConfigError(
            "keycloak.cluster needs an environment and excludes an explicit context/URL.",
            field="keycloak.cluster",
        )
    if not target.context and not target.url and environment:
        targets = find_targets(
            environment, cluster_name=target.cluster, namespace=namespace, route=route
        )
        selected = targets[0] if len(targets) == 1 else None
        if len(targets) > 1:
            raise DirectorySelectionRequired(targets)
        if selected:
            target = replace(target, context=selected.access.context, url=selected.url)
            namespace, route = selected.namespace, selected.route
        else:
            raise DirectorySelectionRequired([])
    if not target.context and not target.url:
        raise DirectorySelectionRequired([])
    values = {
        item.name: getattr(target, item.name)
        for item in fields(target)
        if item.name != "access" and getattr(target, item.name) is not None
    }
    for key in ("shared_realm", "admin_secret", "deployment", "ca_file"):
        if getattr(target, key) is None and key in configured:
            values[key] = configured[key]
    if namespace:
        values["namespace"] = namespace
    if route:
        values["route"] = route
    if target.context:
        values["access"] = cluster_access(environment, target.context)
    return DirectoryTarget(**values)


def directory_credentials(
    target: DirectoryTarget,
    *,
    read_only: bool = False,
) -> dict[str, Any]:
    """Resolve credential references without prompting or administrator fallback for reads."""
    variable = (
        "AI_GRID_DIRECTORY_READ_TOKEN"
        if read_only and target.token_env == "AI_GRID_KEYCLOAK_TOKEN"
        else target.token_env
    )
    token = os.environ.get(variable)
    if token:
        return {"token": token}
    if target.client_id:
        secret = os.environ.get(target.client_secret_env)
        if not secret:
            raise ConfigError(
                f"Set the service-account secret environment variable {target.client_secret_env}."
            )
        return {"client_id": target.client_id, "client_secret": secret}
    if read_only:
        raise ConfigError(
            "Read-only directory discovery needs an explicit token or limited service account; "
            "administrator/bootstrap fallback is disabled.",
            field="keycloak.read-credentials",
        )
    username, password = (
        os.environ.get(target.admin_user_env),
        os.environ.get(target.admin_password_env),
    )
    if username or password:
        if not username or not password:
            raise ConfigError("Set both administrator username and password environment variables.")
        return {"username": username, "password": password}
    if target.access:
        username, password = discovery.bootstrap_credentials(
            target.access, target.namespace, target.admin_secret
        )
        return {"username": username, "password": password}
    raise DirectoryCredentialsRequired(
        "Set an admin token/service-account credential, "
        "or select a hosting context for bootstrap credentials."
    )


@contextmanager
def open_directory(
    environment: Environment | None,
    overrides: DirectoryOverrides | None = None,
    *,
    read_only: bool = False,
    credential_loader: Callable[[DirectoryTarget], dict[str, Any]] | None = None,
) -> Iterator[tuple[Keycloak, list[str]]]:
    """Scope configured protections, verify the endpoint, then resolve admin credentials.

    The GET-only facade does not reduce the privilege of the underlying credential.
    A limited service account is still an independent deployment prerequisite.
    """
    with ExitStack() as stack:
        if environment is not None:
            stack.enter_context(protection_scope(environment.protected))
        target = overrides or DirectoryOverrides()
        if not isinstance(target, DirectoryTarget):
            target = resolve_directory(environment, target)
        if target.context and target.access is None:
            target = replace(target, access=cluster_access(environment, target.context))
        warnings: list[str] = []
        if target.access:
            url = verify_route(
                target.access,
                target.namespace,
                target.route,
                target.url,
                setting="keycloak.url",
                read_route=discovery.discover_url,
            )
            warning = discovery.startup_warning(target.access, target.namespace, target.deployment)
            if warning:
                warnings.append(warning)
        else:
            if not target.url:
                raise ConfigError("Provide a resolved Keycloak URL or context.")
            url = base_url(target.url)
            warnings.append(
                "Startup imports were not inspected without a hosting context; "
                "persistence is unverified."
            )
        target = replace(target, url=url)
        auth = (
            credential_loader(target)
            if credential_loader
            else directory_credentials(target, read_only=read_only)
        )
        verify = tls_context(target.ca_file)
        with http_client(
            base_url=url + "/", verify=verify, network=environment.network if environment else None
        ) as http:
            client = ReadOnlyKeycloak if read_only else Keycloak
            yield client(http, auth_realm=target.auth_realm, **auth), warnings
