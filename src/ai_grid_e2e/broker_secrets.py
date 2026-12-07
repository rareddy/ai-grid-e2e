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
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.cluster_discovery import ClusterAccess, oc
from ai_grid_e2e.environment import Environment, cluster_access
from ai_grid_e2e.errors import AgError, ConfigError
from ai_grid_e2e.identity_providers import valid_secret_name
from ai_grid_e2e.provider_access import ProviderOverrides, resolve_provider

DEFAULT_NAMESPACE = "ai-grid-idp-secrets"
KEY = "client-secret"
MANAGED_BY = ("app.kubernetes.io/managed-by", "ai-grid-e2e")
KEYCLOAK_ANNOTATION = "ai-grid-e2e/keycloak-url"
REALM_ANNOTATION = "ai-grid-e2e/realm"
REALM_ID_ANNOTATION = "ai-grid-e2e/realm-id"


def default_secret_name(realm: str) -> str:
    return realm + "-broker"


def secret_name(realm: str, requested: str | None = None) -> str:
    """``requested``, else ``REALM-broker``; either must satisfy CPA's Secret-name rule."""
    name = requested or default_secret_name(realm)
    if not valid_secret_name(name):
        raise AgError(
            f"Broker Secret name {name!r} is not a valid Kubernetes Secret name "
            "(lowercase letters, digits, '-' and '.'); choose one with --secret-name."
        )
    return name


@dataclass(frozen=True)
class BrokerSecret:
    """Where the Secret lives: name, namespace and the hub's verified access."""

    name: str
    namespace: str = DEFAULT_NAMESPACE
    access: ClusterAccess | None = None

    @property
    def context(self) -> str | None:
        return self.access.context if self.access else None

    def hub(self) -> ClusterAccess:
        if self.access is None:
            raise AgError("Broker Secret has no hub cluster access.")
        return self.access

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
            self.hub(),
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
            self.hub(),
            stdin=json.dumps(document),
        )
        event(
            "broker_secret_created",
            secret_name=self.name,
            namespace=self.namespace,
            context=self.context,
        )

    def delete(self, reviewed: dict[str, Any]) -> None:
        """Delete only the reviewed object: the API server enforces its uid and version."""
        meta = reviewed.get("metadata", {})
        preconditions = {"uid": meta.get("uid"), "resourceVersion": meta.get("resourceVersion")}
        if not all(preconditions.values()):
            raise AgError("Reviewed broker Secret has no uid or resourceVersion; not removed.")
        options = {"kind": "DeleteOptions", "apiVersion": "v1", "preconditions": preconditions}
        path = f"/api/v1/namespaces/{self.namespace}/secrets/{self.name}"
        try:
            oc(
                ["delete", "--raw", path, "-f", "-", "--request-timeout=30s"],
                self.hub(),
                stdin=json.dumps(options),
            )
        except AgError:
            current = self.read()
            if current is None:
                return
            if same_object(current, reviewed):
                raise
            raise AgError("Broker Secret changed after review; it was not removed.") from None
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


def same_object(current: dict[str, Any], reviewed: dict[str, Any]) -> bool:
    """Same uid and resourceVersion: no edit happened since the review."""
    now, then = current.get("metadata", {}), reviewed.get("metadata", {})
    return all(now.get(k) == then.get(k) for k in ("uid", "resourceVersion"))


def remove_secret(plan: SecretPlan, owner: SecretOwner) -> None:
    """Delete only the Secret reviewed in ``plan``, if it is still the same owned object."""
    if plan.existing is None:
        return
    current = plan.target.read()
    if current is None:
        return
    if not owner.owns(current) or not same_object(current, plan.existing):
        raise AgError("Broker Secret changed after review; it was not removed.")
    plan.target.delete(plan.existing)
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
    yield BrokerSecret(name, namespace, cluster_access(environment, target.context))
