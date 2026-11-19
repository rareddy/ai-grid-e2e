"""Local Grid topology and isolated cluster-admin connections."""

import json
import os
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import yaml

from ai_grid_e2e.cluster_discovery import base_url
from ai_grid_e2e.connections import http_client, tls_context
from ai_grid_e2e.errors import ConfigError
from ai_grid_e2e.network import NetworkPolicy


@dataclass(frozen=True)
class Cluster:
    name: str
    role: str | None
    context: str
    api_server: str | None = None
    ca_file: str | None = None
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    token: str | None = field(default=None, repr=False)
    password_env: str | None = None
    token_env: str | None = None
    kubeconfig: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Connection:
    name: str
    context: str
    kubeconfig: str | None = field(default=None, repr=False)


@dataclass
class Environment:
    clusters: list[Cluster]
    keycloak: dict[str, Any] = field(default_factory=dict)
    provider: dict[str, Any] = field(default_factory=dict)
    tenant: dict[str, Any] = field(default_factory=dict)
    selected_context: str | None = None
    protected: dict[str, tuple[str, ...]] = field(default_factory=dict)
    source: Path | None = None
    network: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path, context_name: str | None = None) -> "Environment":
        try:
            with path.open() as stream:
                data = yaml.safe_load(stream)
            if (
                not isinstance(data, dict)
                or data.get("apiVersion") != "ai-grid.io/v1alpha1"
                or data.get("kind") != "Config"
            ):
                raise ConfigError("Expected apiVersion: ai-grid.io/v1alpha1 and kind: Config.")
            contexts = {entry["name"]: entry["context"] for entry in data["contexts"]}
            if len(contexts) != len(data["contexts"]):
                raise ConfigError("Grid context names must be unique.")
            selected = context_name or data.get("current-context")
            if not selected or selected not in contexts:
                raise ConfigError(
                    "Select a valid current-context in the YAML or choose an environment context."
                )
            context = contexts[selected]
            network = context.get("network", {})
            if not isinstance(network, dict):
                raise ConfigError("network must be a configuration mapping.")
            NetworkPolicy.resolve(network)
            entries = data.get("clusters", [])
            inventory = {entry["name"]: entry["cluster"] for entry in entries}
            if len(inventory) != len(entries):
                raise ConfigError("Cluster names must be unique.")
            if any(item.get("password") or item.get("token") for item in inventory.values()):
                if path.stat().st_mode & 0o077:
                    raise ConfigError(
                        "Environment files containing credentials need mode 0600 or stricter."
                    )
            names = context["clusters"]
            if not isinstance(names, list) or not names or len(set(names)) != len(names):
                raise ConfigError(
                    "The selected Grid context needs a nonempty list of unique cluster names."
                )
            aliases = {
                "kube-context": "context",
                "server": "api_server",
                "certificate-authority": "ca_file",
                "password-env": "password_env",
                "token-env": "token_env",
            }
            clusters = []
            for name in names:
                if not isinstance(name, str) or not name.strip():
                    raise ConfigError("Cluster context names must be nonempty strings.")
                # The simple form lists kubeconfig contexts directly; inventory is optional.
                source = inventory[name] if inventory else {}
                item = {aliases.get(key, key): value for key, value in source.items()}
                item["name"] = name
                item.setdefault("context", name)
                item.setdefault("role", None)
                if item.get("api_server"):
                    item["api_server"] = base_url(item["api_server"])
                if item.get("ca_file"):
                    item["ca_file"] = str((path.parent / item["ca_file"]).resolve())
                cluster = Cluster(**item)
                if cluster.role not in (None, "hub", "ingress", "inference", "combined"):
                    raise ConfigError("Cluster role must be hub, ingress, inference, or combined.")
                if (cluster.password or cluster.password_env) and not cluster.username:
                    raise ConfigError("Cluster password authentication requires username.")
                if (
                    cluster.password or cluster.password_env or cluster.token or cluster.token_env
                ) and not cluster.api_server:
                    raise ConfigError("Cluster login credentials require an explicit server.")
                clusters.append(cluster)
            if not clusters or len({c.name for c in clusters}) != len(clusters):
                raise ConfigError("Environment needs clusters with unique names.")
            keycloak_aliases = {
                "shared-realm": "shared_realm",
                "app-client": "app_client",
                "admin-secret": "admin_secret",
                "certificate-authority": "ca_file",
            }
            keycloak = {
                keycloak_aliases.get(key, key): value
                for key, value in context.get("keycloak", {}).items()
            }
            if keycloak.get("ca_file"):
                keycloak["ca_file"] = str((path.parent / keycloak["ca_file"]).resolve())
            provider_aliases = {
                "token-env": "token_env",
                "certificate-authority": "ca_file",
                "login-origin": "login_origin",
                "usage-datasource": "usage_datasource",
                "idp-secret-namespace": "idp_secret_namespace",
            }
            provider = {
                provider_aliases.get(key, key): value
                for key, value in context.get("provider", {}).items()
            }
            if set(provider) - {
                "context",
                "namespace",
                "route",
                "url",
                "token_env",
                "ca_file",
                "login_origin",
                "identities",
                "usage_datasource",
                "idp_secret_namespace",
            }:
                raise ConfigError(
                    "Unsupported provider setting; use URL/context, token-env, login-origin, "
                    "usage-datasource, idp-secret-namespace and identities references."
                )
            if "usage_datasource" in provider and (
                not isinstance(provider["usage_datasource"], str)
                or not provider["usage_datasource"].strip()
            ):
                raise ConfigError("provider.usage-datasource must name a Loki datasource.")
            if "idp_secret_namespace" in provider and (
                not isinstance(provider["idp_secret_namespace"], str)
                or not re.fullmatch(
                    r"[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?", provider["idp_secret_namespace"]
                )
            ):
                raise ConfigError(
                    "provider.idp-secret-namespace must be a Kubernetes namespace name."
                )
            if "identities" in provider:
                provider["identities"] = provider_identities(provider["identities"])
            if "login_origin" in provider and (
                not isinstance(provider["login_origin"], str)
                or not provider["login_origin"].strip()
            ):
                raise ConfigError("provider.login-origin must be a nonempty HTTPS origin.")
            if provider.get("ca_file"):
                provider["ca_file"] = str((path.parent / provider["ca_file"]).resolve())
            tenant_aliases = {
                "user-token-env": "user_token_env",
                "certificate-authority": "ca_file",
                "discovery-context": "discovery_context",
                "login-origin": "login_origin",
            }
            tenant = {
                tenant_aliases.get(key, key): value
                for key, value in context.get("tenant", {}).items()
            }
            if set(tenant) - {
                "url",
                "user_token_env",
                "ca_file",
                "discovery_context",
                "login_origin",
                "browser",
                "identities",
            }:
                raise ConfigError(
                    "Unsupported tenant setting; use URL and user-token-env references."
                )
            if any(
                not isinstance(value, str) or not value.strip()
                for key, value in tenant.items()
                if key != "identities"
            ):
                raise ConfigError("Tenant settings must be nonempty strings.")
            identities = tenant.get("identities", {})
            if not isinstance(identities, dict):
                raise ConfigError(
                    "Tenant identities must map session names to credential references."
                )
            normalized = {}
            for name, identity in identities.items():
                if not isinstance(name, str) or not name.strip() or not isinstance(identity, dict):
                    raise ConfigError(
                        "Each tenant identity needs a name and credential references."
                    )
                identity = {key.replace("-", "_"): value for key, value in identity.items()}
                if (
                    set(identity) - {"username", "password_env", "login_idp", "login_origin"}
                    or not {"username", "password_env"} <= set(identity)
                    or any(not isinstance(v, str) or not v.strip() for v in identity.values())
                ):
                    raise ConfigError(
                        "Tenant identity requires username and password-env; "
                        "optional login-idp/login-origin are supported. "
                        "Never store a password value."
                    )
                normalized[name] = identity
            if "identities" in tenant:
                tenant["identities"] = normalized
            if tenant.get("ca_file"):
                tenant["ca_file"] = str((path.parent / tenant["ca_file"]).resolve())
            protected = context.get("protected", {})
            if (
                not isinstance(protected, dict)
                or set(protected) - {"realms", "organizations", "clusters"}
                or any(
                    not isinstance(values, list)
                    or any(not isinstance(v, str) or not v.strip() for v in values)
                    for values in protected.values()
                )
            ):
                raise ConfigError(
                    "protected requires lists of realm, organization or cluster names."
                )
            return cls(
                clusters,
                keycloak,
                provider,
                tenant,
                selected_context=selected,
                protected={key: tuple(value) for key, value in protected.items()},
                source=path.resolve(),
                network=network,
            )
        except KeyError as error:
            key = error.args[0]
            safe = (
                key
                if key
                in {
                    "contexts",
                    "name",
                    "context",
                    "clusters",
                    "cluster",
                    "username",
                    "password_env",
                }
                else "required field"
            )
            raise ConfigError(
                f"Cannot load environment: missing {safe}; compare its YAML with the example."
            ) from None
        except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError):
            raise ConfigError(
                "Cannot load environment; compare its YAML with examples/environment.example.yaml."
            ) from None


PROVIDER_IDENTITY_FIELDS = frozenset(
    {"username", "password_env", "token_env", "login_idp", "login_origin"}
)


def provider_identities(value: Any) -> dict[str, dict[str, str]]:
    """Validate named provider-console identities: credential references, never values.

    Each identity needs a token reference for API calls, a username/password reference
    for console sign-in, or both. Membership is user-defined: an identity is not
    assumed to have provider permissions (for example, a deliberately unauthorized user).
    """
    if not isinstance(value, dict):
        raise ConfigError("Provider identities must map names to credential references.")
    normalized = {}
    for name, identity in value.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(identity, dict):
            raise ConfigError("Each provider identity needs a name and credential references.")
        identity = {key.replace("-", "_"): item for key, item in identity.items()}
        if (
            set(identity) - PROVIDER_IDENTITY_FIELDS
            or any(not isinstance(v, str) or not v.strip() for v in identity.values())
            or ("password_env" in identity and "username" not in identity)
            or not ("token_env" in identity or "password_env" in identity)
        ):
            raise ConfigError(
                "Provider identity requires token-env, or username with password-env, or both; "
                "optional login-idp/login-origin are supported. Never store a credential value."
            )
        normalized[name] = identity
    return normalized


def load_environment(path: Path, context_name: str | None = None) -> Environment:
    """Load an explicit environment without CLI arguments or ambient-policy changes.

    Client factories scope its configured protections around operations. Loading
    multiple environments alone must not change another active client's policy.
    """
    return Environment.load(path, context_name)


def secret(value: str | None, variable: str | None) -> str | None:
    if variable:
        result = os.environ.get(variable)
        if not result:
            raise ConfigError(f"Set cluster credential environment variable {variable}.")
        return result
    return value


def login_token(cluster: Cluster, network: dict[str, Any] | None = None) -> str:
    """Exchange cluster-admin credentials via the trusted OpenShift OAuth endpoint."""
    token = secret(cluster.token, cluster.token_env)
    if token:
        return token
    password = secret(cluster.password, cluster.password_env)
    if not cluster.username or not password or not cluster.api_server:
        raise ConfigError("Cluster login needs a token or username/password and api_server.")
    try:
        verify = tls_context(cluster.ca_file)
        with http_client(verify=verify, network=network) as http:
            metadata = http.get(cluster.api_server + "/.well-known/oauth-authorization-server")
            if not metadata.is_success:
                raise ConfigError("Cannot discover OpenShift OAuth; check api_server and CA trust.")
            endpoint = base_url(metadata.json()["authorization_endpoint"])
            response = http.get(
                endpoint,
                params={"client_id": "openshift-challenging-client", "response_type": "token"},
                auth=httpx.BasicAuth(cluster.username, password),
                headers={"X-CSRF-Token": "ai-grid-e2e"},
            )
            if response.status_code not in (302, 303):
                raise ConfigError(
                    "Cluster-admin login failed; check credentials and identity-provider support."
                )
            fragment = parse_qs(urlsplit(response.headers.get("Location", "")).fragment)
            tokens = fragment.get("access_token", [])
            if len(tokens) != 1 or not isinstance(tokens[0], str) or not tokens[0]:
                raise ConfigError("Cluster login returned no token; response omitted.")
            return tokens[0]
    except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
        raise ConfigError(
            "Cluster login failed; verify credentials, OAuth availability, and CA trust."
        ) from None


@contextmanager
def connect_cluster(
    cluster: Cluster, network: dict[str, Any] | None = None
) -> Iterator[Connection]:
    """Keep login tokens out of command arguments and the user's kubeconfig."""
    from ai_grid_e2e.cluster_discovery import oc

    has_credentials = any(
        (cluster.token, cluster.token_env, cluster.password, cluster.password_env)
    )
    if not has_credentials:
        identity = oc(
            [
                "config",
                "view",
                "--minify",
                "-o",
                'jsonpath={.clusters[0].cluster.server}{"\\n"}{.clusters[0].cluster.insecure-skip-tls-verify}',
            ],
            cluster.context,
            cluster.kubeconfig,
        ).splitlines()
        if not identity or (cluster.api_server and identity[0].rstrip("/") != cluster.api_server):
            raise ConfigError(
                "Cluster context API server does not match the environment configuration."
            )
        if len(identity) > 1 and identity[1].lower() == "true":
            raise ConfigError("Cluster context disables TLS verification; configure CA trust.")
        yield Connection(cluster.name, cluster.context, cluster.kubeconfig)
        return
    token = login_token(cluster, network) if network else login_token(cluster)
    with tempfile.TemporaryDirectory(prefix="ai-grid-kube-") as directory:
        path = Path(directory) / "config"
        server: dict[str, Any] = {"server": cluster.api_server}
        if cluster.ca_file:
            server["certificate-authority"] = cluster.ca_file
        config = {
            "apiVersion": "v1",
            "kind": "Config",
            "current-context": cluster.context,
            "clusters": [{"name": cluster.name, "cluster": server}],
            "users": [{"name": "test-admin", "user": {"token": token}}],
            "contexts": [
                {
                    "name": cluster.context,
                    "context": {"cluster": cluster.name, "user": "test-admin"},
                }
            ],
        }
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            json.dump(config, stream)
        yield Connection(cluster.name, cluster.context, str(path))
