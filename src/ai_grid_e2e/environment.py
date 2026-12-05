"""Local Grid topology and the kubeconfig contexts ``ag`` may use."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ai_grid_e2e.cluster_discovery import ClusterAccess, base_url, oc
from ai_grid_e2e.errors import ConfigError
from ai_grid_e2e.network import NetworkPolicy


@dataclass(frozen=True)
class Cluster:
    """A Grid cluster and the kubeconfig context ``ag`` may use for it.

    ``api_server``, when set, must match the context's server. Logging in to the
    context is outside ``ag``.
    """

    name: str
    role: str | None
    context: str
    api_server: str | None = None


# Cluster settings that made ``ag`` log in or read another kubeconfig. Access is
# prepared outside ``ag``; the environment file only names the contexts it may use.
REMOVED_CLUSTER_SETTINGS = (
    "username",
    "password",
    "token",
    "password-env",
    "token-env",
    "kubeconfig",
    "certificate-authority",
)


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
    # The kubeconfig file holding the listed contexts (``--kubeconfig``); None uses
    # oc's own default (KUBECONFIG or ~/.kube/config).
    kubeconfig: str | None = None
    _verified: dict[str, ClusterAccess] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    def cluster(self, *, context: str | None = None, name: str | None = None) -> Cluster:
        """The listed cluster for a kubeconfig context or cluster name; nothing else."""
        matches = [
            c
            for c in self.clusters
            if (context is None or c.context == context) and (name is None or c.name == name)
        ]
        if len(matches) > 1:
            raise ConfigError("Context matches multiple environment clusters.", field="clusters")
        if not matches:
            raise ConfigError(
                f"{'Context ' + context if context else 'Cluster ' + str(name)} is not listed "
                "in the selected environment; ag only uses the contexts named there.",
                field="clusters",
            )
        return matches[0]

    def access(self, *, context: str | None = None, name: str | None = None) -> ClusterAccess:
        """Verified access to a listed cluster: its context, server and TLS are checked once."""
        cluster = self.cluster(context=context, name=name)
        if cluster.name not in self._verified:
            self._verified[cluster.name] = verified_access(cluster, self.kubeconfig)
        return self._verified[cluster.name]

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
            for item in inventory.values():
                removed = [key for key in REMOVED_CLUSTER_SETTINGS if key in item]
                if removed:
                    raise ConfigError(
                        "Cluster entries name a kubeconfig context (kube-context) and an "
                        "optional server; ag no longer logs in to clusters or reads another "
                        f"kubeconfig. Remove {', '.join(removed)} and log in to the context "
                        "separately."
                    )
            names = context["clusters"]
            if not isinstance(names, list) or not names or len(set(names)) != len(names):
                raise ConfigError(
                    "The selected Grid context needs a nonempty list of unique cluster names."
                )
            aliases = {"kube-context": "context", "server": "api_server"}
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
                cluster = Cluster(**item)
                if cluster.role not in (None, "hub", "ingress", "inference", "combined"):
                    raise ConfigError("Cluster role must be hub, ingress, inference, or combined.")
                clusters.append(cluster)
            if not clusters or len({c.name for c in clusters}) != len(clusters):
                raise ConfigError("Environment needs clusters with unique names.")
            keycloak_aliases = {
                "shared-realm": "shared_realm",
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
                    "kube-context",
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


def verified_access(cluster: Cluster, kubeconfig: str | None) -> ClusterAccess:
    """Check the context's server against the environment and refuse disabled TLS."""
    access = ClusterAccess(cluster.name, cluster.context, kubeconfig)
    identity = oc(
        [
            "config",
            "view",
            "--minify",
            "-o",
            'jsonpath={.clusters[0].cluster.server}{"\\n"}{.clusters[0].cluster.insecure-skip-tls-verify}',
        ],
        access,
    ).splitlines()
    if not identity or (cluster.api_server and identity[0].rstrip("/") != cluster.api_server):
        raise ConfigError(
            f"Context {cluster.context} is missing from the kubeconfig or its API server "
            "does not match the environment configuration."
        )
    if len(identity) > 1 and identity[1].lower() == "true":
        raise ConfigError("Cluster context disables TLS verification; configure CA trust.")
    return access


def cluster_access(environment: Environment | None, context: str) -> ClusterAccess:
    """Access to ``context`` only when the selected environment file lists it."""
    if environment is None:
        raise ConfigError(
            f"Context {context} needs an environment file that lists it; ag uses only "
            "the cluster contexts named there.",
            field="clusters",
        )
    return environment.access(context=context)
