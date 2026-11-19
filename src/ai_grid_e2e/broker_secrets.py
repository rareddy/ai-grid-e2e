"""The CPA hub Secret holding a company realm's broker client secret.

CPA reads an organization IdP's client secret from a Kubernetes Secret named by
``clientSecretSecretName``, key ``client-secret``, in its IdP-secret namespace
(backend ``AI_GRID_IDP_SECRET_NAMESPACE``, default ``ai-grid-idp-secrets``).
Realm provisioning writes that Secret with the cloud provider admin's hub
access. Secret bytes travel only on oc's stdin; they never reach argv, audit
or output.
"""

import base64
import hashlib
import json
import re
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.cluster_discovery import oc
from ai_grid_e2e.connections import cluster_for_context
from ai_grid_e2e.environment import Cluster, Environment, connect_cluster
from ai_grid_e2e.errors import AgError, ConfigError
from ai_grid_e2e.provider_access import ProviderOverrides, resolve_provider

DEFAULT_NAMESPACE = "ai-grid-idp-secrets"
KEY = "client-secret"
MANAGED_BY = ("app.kubernetes.io/managed-by", "ai-grid-e2e")
KEYCLOAK_ANNOTATION = "ai-grid-e2e/keycloak-url"
REALM_ANNOTATION = "ai-grid-e2e/realm"
REALM_ID_ANNOTATION = "ai-grid-e2e/realm-id"
# CPA's clientSecretSecretName rule (a DNS subdomain name).
NAME = re.compile(r"[a-z0-9]([-a-z0-9.]*[a-z0-9])?")


def default_secret_name(realm: str) -> str:
    return realm + "-broker"


def secret_name(realm: str, requested: str | None = None) -> str:
    """``requested``, else ``REALM-broker``; either must satisfy CPA's Secret-name rule."""
    name = requested or default_secret_name(realm)
    if len(name) > 253 or not NAME.fullmatch(name):
        raise AgError(
            f"Broker Secret name {name!r} is not a valid Kubernetes Secret name "
            "(lowercase letters, digits, '-' and '.'); choose one with --secret-name."
        )
    return name


@dataclass(frozen=True)
class BrokerSecret:
    """Where the Secret lives: hub context/kubeconfig, namespace and name."""

    name: str
    namespace: str = DEFAULT_NAMESPACE
    context: str | None = None
    kubeconfig: str | None = None

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "namespace": self.namespace,
            "context": self.context,
            "key": KEY,
        }

    def read(self) -> dict[str, Any] | None:
        raw = oc(
            [
                "get",
                "secret",
                self.name,
                "-n",
                self.namespace,
                "-o",
                "json",
                "--ignore-not-found",
                "--request-timeout=30s",
            ],
            self.context,
            self.kubeconfig,
        )
        if not raw:
            return None
        try:
            secret = json.loads(raw)
            if not isinstance(secret, dict) or secret.get("kind") != "Secret":
                raise ValueError()
            return secret
        except ValueError:
            raise AgError("Cluster returned unexpected Secret JSON.") from None

    def create(self, value: bytes, owner: "SecretOwner") -> None:
        document = {
            "apiVersion": "v1",
            "kind": "Secret",
            "type": "Opaque",
            "metadata": {
                "name": self.name,
                "namespace": self.namespace,
                "labels": {MANAGED_BY[0]: MANAGED_BY[1]},
                "annotations": owner.annotations(),
            },
            "data": {KEY: base64.b64encode(value).decode()},
        }
        oc(
            ["create", "-f", "-", "--request-timeout=30s"],
            self.context,
            self.kubeconfig,
            stdin=json.dumps(document),
        )
        event(
            "broker_secret_created",
            secret_name=self.name,
            namespace=self.namespace,
            context=self.context,
        )

    def delete(self) -> None:
        oc(
            [
                "delete",
                "secret",
                self.name,
                "-n",
                self.namespace,
                "--ignore-not-found",
                "--wait=true",
                "--request-timeout=30s",
            ],
            self.context,
            self.kubeconfig,
        )
        event(
            "broker_secret_deleted",
            secret_name=self.name,
            namespace=self.namespace,
            context=self.context,
        )


@dataclass(frozen=True)
class SecretOwner:
    """The realm a Secret belongs to; ``realm_id`` is unknown before realm creation."""

    keycloak_url: str
    realm: str
    realm_id: str | None = None

    def annotations(self) -> dict[str, str]:
        if not self.realm_id:
            raise AgError("Broker Secret ownership needs the realm's server ID.")
        return {
            KEYCLOAK_ANNOTATION: self.keycloak_url,
            REALM_ANNOTATION: self.realm,
            REALM_ID_ANNOTATION: self.realm_id,
        }

    def owns(self, secret: dict[str, Any]) -> bool:
        meta = secret.get("metadata", {})
        annotations = meta.get("annotations") or {}
        return (
            (meta.get("labels") or {}).get(MANAGED_BY[0]) == MANAGED_BY[1]
            and annotations.get(KEYCLOAK_ANNOTATION) == self.keycloak_url
            and annotations.get(REALM_ANNOTATION) == self.realm
            and (self.realm_id is None or annotations.get(REALM_ID_ANNOTATION) == self.realm_id)
        )


def stored_value(secret: dict[str, Any]) -> bytes | None:
    try:
        return base64.b64decode((secret.get("data") or {})[KEY], validate=True)
    except (KeyError, TypeError, ValueError):
        return None


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


@dataclass
class SecretPlan:
    """What realm create/remove will do with the hub Secret."""

    target: BrokerSecret
    action: str | None
    existing: dict[str, Any] | None
    retained: str | None = None

    def summary(self) -> dict[str, Any]:
        return {"broker_secret": self.target.describe()}


def plan_secret_create(target: BrokerSecret, owner: SecretOwner) -> SecretPlan:
    existing = target.read()
    if existing is None:
        return SecretPlan(
            target,
            f"Create CPA broker Secret {target.namespace}/{target.name} (key {KEY})",
            None,
        )
    if not owner.owns(existing):
        raise AgError(
            f"Secret {target.namespace}/{target.name} exists and was not created for this "
            "realm; it was not changed. Choose another name with --secret-name."
        )
    return SecretPlan(target, None, existing)


def ensure_secret(target: BrokerSecret, owner: SecretOwner, value: bytes) -> bool:
    """Create the Secret or verify the owned one holds ``value``; return whether created."""
    existing = target.read()
    created = False
    if existing is None:
        target.create(value, owner)
        existing, created = target.read(), True
        if existing is None:
            raise AgError("Broker Secret creation readback failed; inspect before retrying.")
    if not owner.owns(existing):
        raise AgError(
            f"Secret {target.namespace}/{target.name} exists and was not created for this "
            "realm; it was not changed. Choose another name with --secret-name."
        )
    saved = stored_value(existing)
    if saved is None or digest(saved) != digest(value):
        raise AgError(
            f"Secret {target.namespace}/{target.name} differs from the realm's broker client "
            "secret; it was not overwritten and the client secret was not rotated."
        )
    return created


def plan_secret_removal(target: BrokerSecret, owner: SecretOwner) -> SecretPlan:
    existing = target.read()
    if existing is None:
        return SecretPlan(target, None, None)
    if not owner.owns(existing):
        return SecretPlan(
            target,
            None,
            None,
            f"Secret {target.namespace}/{target.name}: not created for this realm",
        )
    return SecretPlan(
        target, f"Remove owned CPA broker Secret {target.namespace}/{target.name}", existing
    )


def remove_secret(plan: SecretPlan, owner: SecretOwner) -> None:
    """Delete only the Secret reviewed in ``plan``, if it is still the same owned object."""
    if plan.existing is None:
        return
    current = plan.target.read()
    if current is None:
        return
    uid = plan.existing.get("metadata", {}).get("uid")
    if not owner.owns(current) or current.get("metadata", {}).get("uid") != uid:
        raise AgError("Broker Secret changed after review; it was not removed.")
    plan.target.delete()
    if plan.target.read() is not None:
        raise AgError("Broker Secret is still present after deletion; inspect before retrying.")


@contextmanager
def open_broker_secret(
    environment: Environment | None,
    name: str,
    *,
    provider: ProviderOverrides | None = None,
) -> Iterator[BrokerSecret]:
    """Connect to the CPA hub (provider context) and yield the Secret location.

    The namespace is ``provider.idp-secret-namespace``, default ``ai-grid-idp-secrets``.
    """
    missing = ConfigError(
        "The CPA broker Secret needs the hub cluster: configure provider.context "
        "or one hub cluster in the environment file.",
        field="provider.context",
    )
    try:
        target = resolve_provider(environment, provider)
    except ConfigError:
        raise missing from None
    if not target.context:
        raise missing
    configured = environment.provider if environment else {}
    namespace = configured.get("idp_secret_namespace", DEFAULT_NAMESPACE)
    with ExitStack() as stack:
        cluster = cluster_for_context(environment, target.context) or Cluster(
            target.context, None, target.context
        )
        if target.kubeconfig:
            cluster = replace(
                cluster, kubeconfig=str(Path(target.kubeconfig).expanduser().resolve())
            )
        connection = stack.enter_context(
            connect_cluster(cluster, environment.network)
            if environment and environment.network
            else connect_cluster(cluster)
        )
        yield BrokerSecret(name, namespace, connection.context, connection.kubeconfig)
