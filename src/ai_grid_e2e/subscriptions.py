"""Organization-scoped subscription catalog provisioning through the provider API."""

import re
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.realm import FLAT_ORG_CLAIM, one, realm_path
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.keycloak.users import UserOptions, company_directory_groups, validate_broker
from ai_grid_e2e.provider import Provider

SUBSCRIPTION_OWNER = "ag-owner"
DNS_NAME = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"


def organization_context(
    kc: Keycloak | None,
    name: str,
    shared_realm: str,
    *,
    provider: Provider,
    realm: str | None = None,
    groups: bool = True,
) -> dict[str, Any]:
    # Organization identity comes exclusively from CPA. Keycloak is used only
    # for the explicitly approved, read-only group discovery/claim validation.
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
    result: dict[str, Any] = {"organization": org, "realm": realm, "groups": {}}
    if not groups:
        return result
    if kc is None:
        raise AgError("Subscription group discovery needs read-only Keycloak access.")
    root = realm_path(shared_realm)
    links = kc.api(root + "/organizations/" + enc(org["id"]) + "/identity-providers")
    aliases = {link["alias"] for link in links}
    candidates: set[str] = set()
    candidate_aliases: dict[str, list[str]] = {}
    prefix = kc.base + "/realms/"
    for identity in kc.api(root + "/identity-provider/instances"):
        issuer = identity.get("config", {}).get("issuer", "")
        if (
            identity.get("alias") not in aliases
            or identity.get("providerId") != "oidc"
            or not identity.get("enabled", True)
            or not issuer.startswith(prefix)
        ):
            continue
        source = unquote(issuer[len(prefix) :])
        if issuer != prefix + enc(source) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", source
        ):
            continue
        if source in (shared_realm, "saas", "master", "main"):
            continue
        if realm is None or source == realm:
            candidates.add(source)
            candidate_aliases.setdefault(source, []).append(identity["alias"])
    if len(candidates) != 1:
        raise AgError(
            "Organization needs one linked local company realm; select a realm to disambiguate."
        )
    selected = candidates.pop()
    if not kc.api(realm_path(selected)).get("enabled", True):
        raise AgError("Organization's company realm is disabled.")
    aliases_for_realm = candidate_aliases[selected]
    if len(aliases_for_realm) != 1:
        raise AgError("Multiple company IdPs match; resolve the organization binding ambiguity.")
    claim_name = validate_broker(
        kc,
        UserOptions(selected, "qe-subscription-check", shared_realm=shared_realm),
        aliases_for_realm[0],
        kc.api(realm_path(selected) + "/users/profile"),
        org,
    )
    result["identity_contract"] = "flat" if claim_name == FLAT_ORG_CLAIM else "legacy"
    result["realm"] = selected
    result["groups"] = company_directory_groups(
        kc, selected, org["id"], native=claim_name == FLAT_ORG_CLAIM
    )
    return result


@dataclass(frozen=True)
class SubscriptionOptions:
    name: str
    organization: str
    groups: tuple[str, ...] = ()
    models: tuple[str, ...] = ()
    token_limit: int | None = None
    window: str | None = None
    unlimited: bool = False
    priority: int = 0
    description: str | None = None
    realm: str | None = None
    shared_realm: str = "saas"

    def validate(self, *, removing: bool = False) -> None:
        if not re.fullmatch(DNS_NAME, self.name):
            raise AgError("Subscription name must be a lowercase DNS label (1–63 characters).")
        if not self.organization.strip():
            raise AgError("Provide the organization name, alias, or ID.")
        if removing:
            return
        if not self.groups:
            raise AgError("Select at least one group.")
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
    base: str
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
            "keycloak_url": self.base,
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
    kc: Keycloak | None,
    provider: Provider,
    options: SubscriptionOptions,
    *,
    removing: bool = False,
    allow_unmanaged: bool = False,
) -> SubscriptionPlan:
    options.validate(removing=removing)
    context = organization_context(
        kc,
        options.organization,
        options.shared_realm,
        provider=provider,
        realm=options.realm,
        groups=not removing,
    )
    org_id = context["organization"]["id"]
    response = provider.call("Subscriptions", "Get", {"id": options.name}, optional=True)
    existing = response.get("object") if response else None
    if response and (not existing or existing.get("id") != options.name):
        raise AgError("Provider returned a different or missing subscription identity.")
    if existing and existing.get("spec", {}).get("organization", {}).get("id") != org_id:
        raise AgError("Subscription belongs to another organization; no changes made.")
    plan = SubscriptionPlan(
        kc.base if kc else "",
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
    missing = set(options.groups) - context["groups"].keys()
    if missing:
        raise AgError(
            "Group definitions are missing from this organization's realm: "
            + ", ".join(sorted(missing))
        )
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


def apply_subscription(
    kc: Keycloak | None, provider: Provider, options: SubscriptionOptions
) -> dict[str, Any]:
    plan = plan_subscription(kc, provider, options)
    if not plan.actions:
        return {"status": "unchanged", **plan.summary()}
    desired = plan.state["desired"]
    marker = "ag-subscription:" + uuid.uuid4().hex
    desired["metadata"]["annotations"][SUBSCRIPTION_OWNER] = marker
    provider.call("Subscriptions", "Create", {"object": desired})
    verified = plan_subscription(kc, provider, options)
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
    kc: Keycloak | None,
    provider: Provider,
    options: SubscriptionOptions,
    *,
    allow_unmanaged: bool = False,
) -> dict[str, Any]:
    plan = plan_subscription(kc, provider, options, removing=True, allow_unmanaged=allow_unmanaged)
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
