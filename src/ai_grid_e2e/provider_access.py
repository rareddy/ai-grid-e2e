"""Resolve configured provider access without CLI arguments or interactive prompts."""

import os
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from ai_grid_e2e import cluster_discovery as discovery
from ai_grid_e2e.audit import event
from ai_grid_e2e.cluster_discovery import base_url, verify_route
from ai_grid_e2e.connections import cluster_for_context, http_client, tls_context
from ai_grid_e2e.environment import Cluster, Environment, connect_cluster
from ai_grid_e2e.errors import ConfigError
from ai_grid_e2e.policy import protection_scope
from ai_grid_e2e.provider import Provider


@dataclass(frozen=True)
class ProviderOverrides:
    """Explicit overrides; unset fields use environment defaults. No credential values."""

    context: str | None = None
    cluster: str | None = None
    url: str | None = None
    namespace: str | None = None
    route: str | None = None
    ca_file: str | None = None
    token_env: str | None = None
    kubeconfig: str | None = None
    identity: str | None = None


@dataclass(frozen=True)
class ProviderTarget:
    context: str | None
    url: str | None
    namespace: str
    route: str
    token_env: str
    ca_file: str | None = None
    kubeconfig: str | None = None
    identity: str | None = None


@dataclass(frozen=True)
class ProviderIdentity:
    """A configured provider-console identity: references only, never credential values.

    ``login_origin`` is the trusted origin (for example the hub OpenShift OAuth server)
    where browser automation may enter this identity's username and password.
    """

    name: str
    username: str | None = None
    password_env: str | None = None
    token_env: str | None = None
    login_idp: str | None = None
    login_origin: str | None = None


def provider_identity(environment: Environment | None, name: str) -> ProviderIdentity:
    """Return ``provider.identities.NAME`` with the provider login-origin as default."""
    configured = environment.provider if environment else {}
    identities = configured.get("identities", {})
    if name not in identities:
        raise ConfigError(
            "Select a configured provider identity from provider.identities.",
            field="provider.identity",
        )
    values = dict(identities[name])
    values.setdefault("login_origin", configured.get("login_origin"))
    return ProviderIdentity(name=name, **values)


def resolve_provider(
    environment: Environment | None, overrides: ProviderOverrides | ProviderTarget | None = None
) -> ProviderTarget:
    """Apply overrides, configured provider settings, then hub/sole-cluster defaults."""
    if isinstance(overrides, ProviderTarget):
        return overrides
    overrides = overrides or ProviderOverrides()
    configured = environment.provider if environment else {}
    context = overrides.context
    url = overrides.url or configured.get("url")
    if overrides.cluster:
        if not environment or context or overrides.url:
            raise ConfigError(
                "provider.cluster requires an environment and excludes an explicit host.",
                field="provider.cluster",
            )
        matches = [c for c in environment.clusters if c.name == overrides.cluster]
        if len(matches) != 1:
            raise ConfigError("Select a hosting provider cluster from the environment file.")
        context = matches[0].context
    context = context or configured.get("context")
    if not context and not url and environment:
        hubs = [c for c in environment.clusters if c.role == "hub"]
        if len(hubs) == 1:
            context = hubs[0].context
        elif len(environment.clusters) == 1:
            context = environment.clusters[0].context
    if not context and not url:
        raise ConfigError("Configure provider.context or provider.url.")
    token_env = overrides.token_env
    if overrides.identity:
        identity = provider_identity(environment, overrides.identity)
        token_env = token_env or identity.token_env
        if not token_env:
            raise ConfigError(
                f"Provider identity {overrides.identity} has no token-env; "
                "API access needs a token reference.",
                field="provider.identity",
            )
    return ProviderTarget(
        context=context,
        kubeconfig=str(overrides.kubeconfig) if overrides.kubeconfig else None,
        url=base_url(url) if url else None,
        namespace=overrides.namespace or configured.get("namespace", "ai-grid-provider-console"),
        route=overrides.route or configured.get("route", "ai-grid-provider-console"),
        ca_file=overrides.ca_file or configured.get("ca_file"),
        token_env=token_env or configured.get("token_env", "AI_GRID_PROVIDER_TOKEN"),
        identity=overrides.identity,
    )


@contextmanager
def open_provider(
    environment: Environment | None, overrides: ProviderOverrides | ProviderTarget | None = None
) -> Iterator[Provider]:
    """Discover the target, resolve its token/CA and yield an authenticated client."""
    target = (
        overrides
        if isinstance(overrides, ProviderTarget)
        else resolve_provider(environment, overrides)
    )
    with ExitStack() as stack:
        if environment is not None:
            stack.enter_context(protection_scope(environment.protected))
        context, kubeconfig, url = target.context, target.kubeconfig, target.url
        if context:
            cluster = cluster_for_context(environment, context) or Cluster(context, None, context)
            if target.kubeconfig:
                cluster = replace(
                    cluster, kubeconfig=str(Path(target.kubeconfig).expanduser().resolve())
                )
            connection = stack.enter_context(
                connect_cluster(cluster, environment.network)
                if environment and environment.network
                else connect_cluster(cluster)
            )
            kubeconfig = connection.kubeconfig
        if context:
            url = verify_route(
                context,
                target.namespace,
                target.route,
                kubeconfig,
                url,
                field="provider.url",
                read_route=discovery.discover_url,
            )
        if not url:
            raise ConfigError("Configure provider.url or a hosting provider.context.")
        variable = target.token_env
        token = os.environ.get(variable)
        if not token and (variable != "AI_GRID_PROVIDER_TOKEN" or target.identity):
            # A named identity never falls back to the hosting context's own login.
            raise ConfigError(f"Set provider token environment variable {variable}.")
        if not token and context:
            token = discovery.oc(["whoami", "--show-token"], context, kubeconfig)
        if not token:
            raise ConfigError(f"Set {variable} to an OpenShift provider-console token.")
        verify = tls_context(target.ca_file, label="trusted provider")
        event(
            "provider_target",
            provider_url=url,
            context=context,
            namespace=target.namespace,
            identity=target.identity,
        )
        with http_client(
            base_url=url + "/", verify=verify, network=environment.network if environment else None
        ) as http:
            yield Provider(http, token)
