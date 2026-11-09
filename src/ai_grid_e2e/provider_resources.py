"""Provider resource lookup, guarded patch planning and optimistic application."""

from dataclasses import dataclass
from typing import Any

from ai_grid_e2e.errors import AgError, ContractError
from ai_grid_e2e.models import placement_clusters
from ai_grid_e2e.organizations import validate_organization_name
from ai_grid_e2e.patching import prepare, verify_patch
from ai_grid_e2e.policy import is_protected
from ai_grid_e2e.provider import Provider


def catalog_items(provider: Provider, service: str, name: str | None) -> list[dict[str, Any]]:
    if name is None:
        items = provider.items(service)
    elif service == "Tenants":
        items = [
            item
            for item in provider.items(service)
            if name in (item.get("id"), item.get("metadata", {}).get("name"))
        ]
        if len(items) != 1:
            raise AgError("Organization name/ID is missing or ambiguous in the provider catalog.")
    else:
        response = provider.call(service, "Get", {"id": name}, optional=True)
        if response is None:
            raise AgError("Resource is not available in the provider catalog.")
        item = response.get("object")
        if not isinstance(item, dict):
            raise AgError("Provider returned invalid catalog resource metadata.")
        items = [item]
    if any(
        not isinstance(item, dict)
        or not isinstance(item.get("id"), str)
        or not item["id"].strip()
        or not isinstance(item.get("spec", {}), dict)
        or not isinstance(item.get("status", {}), dict)
        for item in items
    ):
        raise AgError("Provider returned invalid catalog resource metadata.")
    if name is not None and service != "Tenants" and items[0]["id"] != name:
        raise AgError("Provider returned a different resource than requested.")
    return items


def check_model_placement(provider: Any, updated: dict[str, Any]) -> None:
    placement = updated.get("spec", {}).get("placement", {})
    expressions = placement.get("labelSelector", {}).get("matchExpressions", [])
    targets: set[str] = set()
    for expression in expressions:
        if expression.get("key") == "name" and expression.get("operator") == "In":
            names = expression.get("values", [])
            if not isinstance(names, list) or any(not isinstance(n, str) for n in names):
                raise AgError("Placement requires exact cluster names.")
            targets.update(names)
    if not targets:
        raise AgError("Placement must include a nonempty name In cluster selector.")
    if targets - set(placement_clusters(provider)):
        raise AgError("Placement includes clusters that are not eligible inference targets.")


def selector_matches(labels: dict[str, Any], selector: dict[str, Any]) -> bool:
    if any(labels.get(k) != v for k, v in selector.get("matchLabels", {}).items()):
        return False
    for expression in selector.get("matchExpressions", []):
        key, operation, values = (
            expression.get("key"),
            expression.get("operator"),
            expression.get("values", []),
        )
        if operation == "In" and labels.get(key) not in values:
            return False
        if operation == "NotIn" and labels.get(key) in values:
            return False
        if operation == "Exists" and key not in labels:
            return False
        if operation == "DoesNotExist" and key in labels:
            return False
        if operation not in ("In", "NotIn", "Exists", "DoesNotExist"):
            raise ContractError(
                "Unsupported model placement selector; cannot prove cluster safety."
            )
    return True


def cluster_guard(provider: Any, current: dict[str, Any], updated: dict[str, Any]) -> bool:
    before = current.get("metadata", {}).get("labels", {})
    after = updated.get("metadata", {}).get("labels", {})
    if is_protected("cluster", current["id"]) or before.get("local-cluster") == "true":
        raise AgError("The management hub is protected.")
    models = provider.items("Models") if before != after else []
    affected = []
    for model in models:
        selector = model.get("spec", {}).get("placement", {}).get("labelSelector")
        if not selector:
            # An incomplete placement cannot establish that withdrawing capacity is safe.
            if any(before.get(k) != after.get(k) for k in ("ai-grid/enabled", "ai-grid/role")):
                affected.append(model["id"])
            continue
        capacity_withdrawn = (
            before.get("ai-grid/enabled") == "true" and after.get("ai-grid/enabled") != "true"
        ) or (
            before.get("ai-grid/role") in ("inference", "combined")
            and after.get("ai-grid/role") not in ("inference", "combined")
        )
        if selector_matches(before, selector) and (
            capacity_withdrawn or not selector_matches(after, selector)
        ):
            affected.append(model["id"])
    capacity_changed = any(
        before.get(k) != after.get(k) for k in ("ai-grid/enabled", "ai-grid/role")
    )
    disruptive = bool(capacity_changed or affected)
    if disruptive:
        if affected:
            raise AgError(
                "Cluster label update withdraws deployed model placement; "
                "withdraw those models first."
            )
        if before.get("ai-grid/role") in ("ingress", "combined"):
            others = [
                c
                for c in provider.items("Clusters")
                if c["id"] != current["id"]
                and c.get("metadata", {}).get("labels", {}).get("ai-grid/enabled") == "true"
                and c.get("metadata", {}).get("labels", {}).get("ai-grid/role")
                in ("ingress", "combined")
                and c.get("status", {}).get("available") is True
            ]
            if not others:
                raise AgError("The last available ingress is protected.")
    return bool(disruptive)


@dataclass(frozen=True)
class PatchPlan:
    service: str
    current: dict[str, Any]
    updated: dict[str, Any]
    mask: str
    disruptive: bool


def plan_patch(provider: Provider, service: str, name: str, patch: Any) -> PatchPlan:
    if service not in ("Tenants", "Models", "Subscriptions", "Clusters"):
        raise AgError("Unsupported patch resource.")
    current = catalog_items(provider, service, name)[0]
    if service == "Tenants" and is_protected(
        "organization", str(current.get("metadata", {}).get("name", ""))
    ):
        raise AgError("Seeded/shared organizations are protected.")
    updated, mask = prepare(service, current, patch)
    if service == "Tenants":
        new_name = updated.get("metadata", {}).get("name")
        validate_organization_name(new_name)
        if is_protected("organization", new_name) or is_protected("organization", current["id"]):
            raise AgError("Seeded/shared organizations are protected.")
    if service == "Models" and "placement" in patch.get("spec", {}):
        check_model_placement(provider, updated)
    disruptive = service == "Clusters" and cluster_guard(provider, current, updated)
    return PatchPlan(service, current, updated, mask, bool(disruptive))


def patch_resource(
    provider: Provider,
    service: str,
    name: str,
    patch: Any,
    *,
    expected_version: int | None = None,
    confirmed_cluster: str | None = None,
) -> dict[str, Any]:
    plan = plan_patch(provider, service, name, patch)
    version = plan.current["metadata"]["version"]
    if expected_version is not None and version != expected_version:
        raise AgError("Resource changed after preview; review a fresh preview before patching.")
    if plan.disruptive and confirmed_cluster != plan.current["id"]:
        raise AgError("Disruptive updates require confirmation of the exact cluster name.")
    response = provider.call(
        service,
        "Update",
        {
            "object": plan.updated,
            "updateMask": plan.mask,
            "lock": True,
        },
    )
    if not response or response.get("object", {}).get("id") != plan.current["id"]:
        raise AgError("Update response did not verify the target; inspect before retrying.")
    verified = catalog_items(provider, service, plan.current["id"])[0]
    verify_patch(plan.updated, verified, plan.mask)
    return {
        "status": "saved",
        "id": verified["id"],
        "version": verified.get("metadata", {}).get("version"),
        "note": "Catalog saved; serving convergence must be checked separately.",
    }
