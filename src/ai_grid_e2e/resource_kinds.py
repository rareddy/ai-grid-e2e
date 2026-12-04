"""One description per resource kind, read instead of per-module kind tables.

The ``-f`` document loader, provider patch planning and catalog lookups all take
their per-kind rules from these descriptors: document fields, the provider
service, patchable fields, protected names and provider-backed patch guards.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from ai_grid_e2e.errors import AgError, ValidationError
from ai_grid_e2e.provider_guards import (
    cluster_patch_guard,
    model_patch_guard,
    organization_patch_guard,
    organization_patch_normalize,
)

PatchGuard = Callable[[Any, dict[str, Any], dict[str, Any], dict[str, Any]], bool]
PatchNormalizer = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], None]


def validate_organization_name(name: Any) -> None:
    if (
        not isinstance(name, str)
        or len(name) > 253
        or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in name.split(".")
        )
    ):
        raise ValidationError("CPA organization names must be lowercase DNS names.")


@dataclass(frozen=True)
class ResourceKind:
    kind: str
    """Document kind, for example ``Organization``."""
    name: str
    """CLI resource word, for example ``organization``."""
    plural: str
    verbs: frozenset[str] = frozenset()
    """Verbs that accept a ``-f`` document of this kind."""
    spec: Mapping[str, str] = field(default_factory=dict)
    """Document ``spec`` field -> CLI option destination."""
    metadata: frozenset[str] = frozenset()
    """Document metadata keys allowed besides ``name``."""
    requires: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    """Verb (``*`` for every document) -> required document paths."""
    empty_lists: Mapping[str, str] = field(default_factory=dict)
    """Spec field whose empty array selects a boolean option instead."""
    service: str | None = None
    """Provider catalog service."""
    named_lookup: bool = False
    """Exact reads match the mutable name or the ID, not only the ID."""
    patchable: Mapping[str, frozenset[str]] = field(default_factory=dict)
    """Patch section -> fields a merge patch may change."""
    separate: tuple[frozenset[str], ...] = ()
    """Field paths that must be patched in separate updates."""
    protection: str | None = None
    """Policy kind protecting the current and resulting names."""
    name_rule: Callable[[Any], None] | None = None
    """Validates a resulting ``metadata.name``."""
    guard: PatchGuard | None = None
    """Provider-backed patch check; returns whether the update is disruptive."""
    normalize: PatchNormalizer | None = None
    """Adjusts the merged update after the guard passes (current, updated, patch)."""
    impact: Mapping[str, str] = field(default_factory=dict)
    """Patched field path -> impact warning shown in the preview."""

    def __post_init__(self) -> None:
        # These are shared policy descriptors: freezing the dataclass alone leaves
        # caller-supplied dictionaries (and their collections) mutable.
        for name in ("spec", "empty_lists", "impact"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))
        object.__setattr__(
            self, "requires", MappingProxyType({k: tuple(v) for k, v in self.requires.items()})
        )
        object.__setattr__(
            self,
            "patchable",
            MappingProxyType({k: frozenset(v) for k, v in self.patchable.items()}),
        )
        object.__setattr__(self, "verbs", frozenset(self.verbs))
        object.__setattr__(self, "metadata", frozenset(self.metadata))
        object.__setattr__(self, "separate", tuple(frozenset(v) for v in self.separate))

    def required(self, verb: str) -> tuple[str, ...]:
        return (*self.requires.get("*", ()), *self.requires.get(verb, ()))


LIFECYCLE = frozenset({"create", "remove", "get"})

KINDS = (
    ResourceKind("Realm", "realm", "realms", verbs=LIFECYCLE),
    ResourceKind(
        "Group",
        "group",
        "groups",
        verbs=LIFECYCLE,
        metadata=frozenset({"realm"}),
        requires={"*": ("metadata.realm",)},
    ),
    ResourceKind(
        "User",
        "user",
        "users",
        verbs=LIFECYCLE | {"patch"},
        metadata=frozenset({"realm"}),
        requires={"*": ("metadata.realm",)},
        spec={
            "email": "email",
            "firstName": "first_name",
            "lastName": "last_name",
            "groups": "group",
            "roles": "role",
            "organization": "organization_alias",
            "passwordEnv": "password_env",
            "permanentPassword": "permanent_password",
            "verifyTestEmail": "verify_test_email",
        },
        empty_lists={"groups": "no_groups"},
    ),
    ResourceKind(
        "Organization",
        "organization",
        "organizations",
        verbs=LIFECYCLE | {"patch"},
        requires={"create": ("spec.domains",)},
        spec={
            "domains": "domain",
            "realm": "realm",
            "issuer": "issuer",
            "brokerClientId": "broker_client_id",
            "clientSecretName": "client_secret_name",
        },
        service="Tenants",
        named_lookup=True,
        patchable={
            "metadata": frozenset({"name"}),
            "spec": frozenset({"domains", "identityProvider"}),
        },
        protection="organization",
        name_rule=validate_organization_name,
        guard=organization_patch_guard,
        normalize=organization_patch_normalize,
        impact={
            "spec.identityProvider": (
                "Changes how every member of the organization signs in; a wrong value "
                "can stop sign-in until corrected."
            )
        },
    ),
    ResourceKind(
        "Subscription",
        "subscription",
        "subscriptions",
        verbs=LIFECYCLE | {"patch"},
        metadata=frozenset({"organization"}),
        requires={
            "create": ("metadata.organization", "spec.groups", "spec.models"),
            "remove": ("metadata.organization",),
        },
        spec={
            "realm": "realm",
            "groups": "group",
            "models": "model",
            "tokenLimit": "token_limit",
            "window": "window",
            "unlimited": "unlimited",
            "priority": "priority",
            "description": "description",
        },
        service="Subscriptions",
        patchable={"spec": frozenset({"owner", "modelRefs", "priority"})},
    ),
    ResourceKind(
        "Model",
        "model",
        "models",
        verbs=frozenset({"deploy", "undeploy", "get", "patch"}),
        requires={"deploy": ("spec.uri", "spec.targetClusters")},
        spec={
            "uri": "uri",
            "targetClusters": "target_cluster",
            "replicas": "replicas",
            "baseRefs": "base_ref",
            "runtime": "runtime",
            "image": "image",
            "requests": "request",
            "limits": "limit",
        },
        service="Models",
        patchable={
            "spec": frozenset(
                {
                    "model",
                    "replicas",
                    "baseRefs",
                    "runtime",
                    "router",
                    "main",
                    "scaling",
                    "placement",
                    "rollout",
                }
            )
        },
        separate=(frozenset({"spec.replicas", "spec.scaling"}),),
        guard=model_patch_guard,
    ),
    ResourceKind(
        "APIKey",
        "api-key",
        "api-keys",
        verbs=frozenset({"create", "remove", "get"}),
        requires={"create": ("spec.subscription",)},
        spec={
            "subscription": "subscription",
            "expiresIn": "expires_in",
            "description": "description",
        },
    ),
    ResourceKind(
        "Cluster",
        "cluster",
        "clusters",
        verbs=frozenset({"get", "patch"}),
        service="Clusters",
        patchable={"metadata": frozenset({"labels", "annotations"})},
        guard=cluster_patch_guard,
    ),
)

_BY_KIND = {k.kind: k for k in KINDS}
_BY_NAME = {k.name: k for k in KINDS}
_BY_SERVICE = {k.service: k for k in KINDS if k.service}
DOCUMENT_VERBS = frozenset().union(*(k.verbs for k in KINDS))


def by_kind(kind: str) -> ResourceKind | None:
    return _BY_KIND.get(kind)


def by_name(name: str) -> ResourceKind:
    if name not in _BY_NAME:
        raise AgError("Unsupported resource kind.")
    return _BY_NAME[name]


def by_service(service: str) -> ResourceKind:
    if service not in _BY_SERVICE:
        raise AgError("Unsupported provider resource.")
    return _BY_SERVICE[service]
