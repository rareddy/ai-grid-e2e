"""Organization-scoped subscription catalog provisioning through the provider API."""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.provider import Provider

SUBSCRIPTION_OWNER = "ag-owner"
DNS_NAME = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"


def one(items: list[dict[str, Any]], label: str) -> dict[str, Any] | None:
    if len(items) > 1:
        raise AgError(f"Multiple matches for {label}; resolve ambiguity before proceeding.")
    return items[0] if items else None


def organization_context(provider: Provider, name: str) -> dict[str, Any]:
    """Resolve organization identity exclusively through CPA."""
    found = one(
        [
            item
            for item in provider.items("Tenants")
            if name in (item.get("metadata", {}).get("name"), item.get("id"))
        ],
        "CPA organization name/ID",
    )
    if not found:
        raise AgError("No enabled organization matches in CPA; use its exact name or ID.")
    response = provider.call("Tenants", "Get", {"id": found["id"]})
    tenant = response.get("object") if response else None
    if not tenant or tenant.get("id") != found["id"]:
        raise AgError("CPA organization lookup and exact read do not match.")
    org = {"id": tenant["id"], "name": tenant.get("metadata", {}).get("name")}
    if not isinstance(org["name"], str) or not org["name"]:
        raise AgError("CPA organization metadata has no name.")
    return {"organization": org}


@dataclass(frozen=True)
class SubscriptionOptions:
    name: str
    organization: str
    groups: Sequence[str] = ()
    models: tuple[str, ...] = ()
    token_limit: int | None = None
    window: str | None = None
    unlimited: bool = False
    priority: int = 0
    description: str | None = None
    realm: str | None = None
    shared_realm: str = "saas"
    identity_contract: str = "flat"

    def __post_init__(self) -> None:
        if isinstance(self.groups, (str, bytes)) or not isinstance(self.groups, Sequence):
            raise AgError("Groups must be a list or tuple of group names.")
        if any(not isinstance(group, str) for group in self.groups):
            raise AgError("Groups must contain only group names.")
        object.__setattr__(self, "groups", tuple(self.groups))
        if self.identity_contract not in ("flat", "legacy"):
            raise AgError("Identity contract must be flat or legacy.")

    def validate(self, *, removing: bool = False) -> None:
        if not re.fullmatch(DNS_NAME, self.name):
            raise AgError("Subscription name must be a lowercase DNS label (1–63 characters).")
        if not self.organization.strip():
            raise AgError("Provide the organization name, alias, or ID.")
        if removing:
            return
        if not self.groups:
            raise AgError(
                "Provide at least one group (--group NAME, spec.groups, or interactive entry)."
            )
        if any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", group) for group in self.groups
        ):
            raise AgError("This provider supports bare group names, not nested group paths.")
        if not self.models or any(not re.fullmatch(DNS_NAME, model) for model in self.models):
            raise AgError("Select at least one valid model ID.")
        if not -(2**31) <= self.priority < 2**31:
            raise AgError("Priority must fit a signed 32-bit integer.")
        if self.unlimited:
            if self.token_limit is not None or self.window is not None:
                raise AgError("Unlimited access cannot be combined with a token limit or window.")
            return
        if self.token_limit is None or not 1 <= self.token_limit <= 1_000_000_000:
            raise AgError(
                "Provide a token limit between 1 and 1000000000, or select unlimited access."
            )
        if not self.window or not re.fullmatch(r"[1-9][0-9]{0,3}[smh]", self.window):
            raise AgError("Provide a window such as 30s, 1m, or 2h (1–9999 s/m/h).")
        if self.window.endswith("h") and int(self.window[:-1]) > 8784:
            raise AgError("Token window cannot exceed 8784h (366 days).")

    def desired(self, org_id: str) -> dict[str, Any]:
        models = []
        for model in sorted(set(self.models)):
            ref: dict[str, Any] = {"name": model}
            if self.unlimited:
                ref["unlimited"] = True
            else:
                ref["tokenRateLimits"] = [{"limit": str(self.token_limit), "window": self.window}]
            models.append(ref)
        metadata: dict[str, Any] = {"name": self.name, "annotations": {}}
        if self.description is not None:
            metadata["annotations"]["openshift.io/description"] = self.description
        return {
            "id": self.name,
            "metadata": metadata,
            "spec": {
                "organization": {"id": org_id},
                "owner": {"groups": sorted(set(self.groups))},
                "modelRefs": models,
                "priority": self.priority,
            },
        }


def comparable(
    subscription: dict[str, Any], org_id: str, *, plain_groups: bool = False
) -> dict[str, Any]:
    spec = subscription.get("spec", {})
    refs = []
    for model in spec.get("modelRefs", []):
        refs.append(
            {
                "id": model.get("modelId") or model["name"],
                "unlimited": bool(model.get("unlimited", False)),
                "namespace": "" if model.get("modelId") else model.get("namespace", ""),
                "billingRate": model.get("billingRate", {}),
                "guardrails": model.get("guardrails", []),
                "limits": sorted(
                    (int(limit["limit"]), limit["window"])
                    for limit in model.get("tokenRateLimits", [])
                ),
            }
        )
    return {
        "organization": spec.get("organization", {}).get("id"),
        "groups": sorted(
            set(
                group if plain_groups else group.removeprefix(org_id + "/")
                for group in spec.get("owner", {}).get("groups", [])
            )
        ),
        "users": sorted(spec.get("owner", {}).get("users", [])),
        "models": sorted(refs, key=lambda ref: ref["id"]),
        "priority": spec.get("priority", 0),
        "tokenMetadata": spec.get("tokenMetadata", {}),
        "guardrails": spec.get("guardrails", []),
        "inferencePriority": spec.get("inferencePriority"),
    }


@dataclass
class SubscriptionPlan:
    provider_url: str
    options: SubscriptionOptions
    state: dict[str, Any]
    actions: list[str] = field(default_factory=list)
    operation: str = "create-subscription"
    warnings: list[str] = field(
        default_factory=lambda: [
            "Provider changes are catalog writes. Live reconciliation, access, "
            "and cleanup require separate verification."
        ]
    )

    def summary(self) -> dict[str, Any]:
        org = self.state["organization"]
        return {
            "provider_url": self.provider_url,
            "operation": self.operation,
            "subscription": self.options.name,
            "organization": org.get("name", org.get("alias")),
            "organization_id": org["id"],
            "realm": self.state.get("realm"),
            "groups": list(self.options.groups),
            "identity_contract": self.state.get("identity_contract"),
            "maas_groups": [
                group if self.state.get("identity_contract") == "flat" else org["id"] + "/" + group
                for group in sorted(set(self.options.groups))
            ],
            "policy_groups": [
                group if self.state.get("identity_contract") == "flat" else org["id"] + "/" + group
                for group in sorted(set(self.options.groups))
            ],
            "desired": self.state.get("desired"),
            "actions": self.actions,
            "warnings": self.warnings,
            "catalog_version": (self.state.get("existing") or {})
            .get("metadata", {})
            .get("version"),
        }


def plan_subscription(
    provider: Provider,
    options: SubscriptionOptions,
    *,
    removing: bool = False,
    allow_unmanaged: bool = False,
) -> SubscriptionPlan:
    options.validate(removing=removing)
    context = organization_context(provider, options.organization)
    context["identity_contract"] = options.identity_contract
    context["realm"] = options.realm
    org_id = context["organization"]["id"]
    response = provider.call("Subscriptions", "Get", {"id": options.name}, optional=True)
    existing = response.get("object") if response else None
    if response and (not existing or existing.get("id") != options.name):
        raise AgError("Provider returned a different or missing subscription identity.")
    if existing and existing.get("spec", {}).get("organization", {}).get("id") != org_id:
        raise AgError("Subscription belongs to another organization; no changes made.")
    plan = SubscriptionPlan(
        provider.base,
        options,
        {
            **context,
            "existing": existing,
            "policies": response.get("authPolicies", []) if response else [],
        },
        operation="remove-subscription" if removing else "create-subscription",
    )
    if removing:
        if not existing:
            return plan
        marker = existing.get("metadata", {}).get("annotations", {}).get(SUBSCRIPTION_OWNER, "")
        if not isinstance(marker, str) or not re.fullmatch(r"ag-subscription:[0-9a-f]{32}", marker):
            if not allow_unmanaged:
                raise AgError(
                    "Subscription has no utility ownership marker; "
                    "review the allow_unmanaged setting."
                )
            plan.warnings.append(
                "Unmanaged subscription: this utility cannot establish its creator."
            )
        version = existing.get("metadata", {}).get("version")
        if not isinstance(version, int) or version < 1:
            raise AgError(
                "Provider returned no usable catalog version; refusing unlocked deletion."
            )
        plan.actions.append(
            "Remove subscription catalog entry and its managed policy " + options.name + "-policy"
        )
        plan.warnings.append(
            "Removal affects access and subscription-bound keys after reconciliation; "
            "users/groups are retained."
        )
        return plan
    available = {model["id"] for model in provider.items("Models")}
    if set(options.models) - available:
        raise AgError("Selected model ID is absent from the provider catalog.")
    desired = options.desired(org_id)
    plan.state["desired"] = desired
    if existing:
        plain_groups = context["identity_contract"] == "flat"
        if comparable(existing, org_id, plain_groups=plain_groups) != comparable(
            desired, org_id, plain_groups=plain_groups
        ):
            raise AgError(
                "Existing subscription differs; create will not overwrite its groups/models/limits."
            )
        if (
            options.description is not None
            and existing.get("metadata", {}).get("annotations", {}).get("openshift.io/description")
            != options.description
        ):
            raise AgError("Existing subscription description differs; no changes made.")
        policy = one(
            [item for item in plan.state["policies"] if item.get("id") == options.name + "-policy"],
            "managed subscription access policy",
        )
        expected_groups = sorted(
            group if plain_groups else org_id + "/" + group for group in set(options.groups)
        )
        expected_models = {
            (ref["name"], ref.get("namespace", "")) for ref in existing["spec"]["modelRefs"]
        }
        if (
            not policy
            or sorted(policy.get("subjectGroups", [])) != expected_groups
            or policy.get("subjectUsers")
            or {(ref["name"], ref.get("namespace", "")) for ref in policy.get("modelRefs", [])}
            != expected_models
        ):
            raise AgError(
                "Matching managed policy was not verified in the provider catalog; "
                "inspect before retrying."
            )
    else:
        plan.actions.append("Create subscription and managed access policy in the provider catalog")
    return plan


def apply_subscription(provider: Provider, options: SubscriptionOptions) -> dict[str, Any]:
    plan = plan_subscription(provider, options)
    if not plan.actions:
        return {"status": "unchanged", **plan.summary()}
    desired = plan.state["desired"]
    marker = "ag-subscription:" + uuid.uuid4().hex
    desired["metadata"]["annotations"][SUBSCRIPTION_OWNER] = marker
    provider.call("Subscriptions", "Create", {"object": desired})
    verified = plan_subscription(provider, options)
    existing = verified.state["existing"]
    if (
        verified.actions
        or not existing
        or existing.get("metadata", {}).get("annotations", {}).get(SUBSCRIPTION_OWNER) != marker
    ):
        raise AgError(
            "Subscription creation did not converge in the catalog; inspect before retrying."
        )
    return {"status": "saved", "delivery": "reconciliation-not-verified", **verified.summary()}


def remove_subscription(
    provider: Provider,
    options: SubscriptionOptions,
    *,
    allow_unmanaged: bool = False,
) -> dict[str, Any]:
    plan = plan_subscription(provider, options, removing=True, allow_unmanaged=allow_unmanaged)
    if plan.actions:
        provider.call(
            "Subscriptions",
            "Delete",
            {
                "id": options.name,
                "resourceVersion": plan.state["existing"]["metadata"]["version"],
            },
        )
        if provider.call("Subscriptions", "Get", {"id": options.name}, optional=True) is not None:
            raise AgError("Subscription remains in the provider catalog; removal incomplete.")
    return {
        "status": "catalog-entry-absent",
        "delivery": "live-cleanup-not-verified",
        **plan.summary(),
        "actions": [],
        "completed_actions": plan.actions,
    }
