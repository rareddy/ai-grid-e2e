"""Provider resource lookup, guarded patch planning and optimistic application."""

from dataclasses import dataclass
from typing import Any

from ai_grid_e2e.errors import AgError, NotFoundError
from ai_grid_e2e.patching import prepare, verify_patch
from ai_grid_e2e.policy import is_protected
from ai_grid_e2e.provider import Provider
from ai_grid_e2e.provider_guards import check_model_placement as check_model_placement
from ai_grid_e2e.provider_guards import cluster_guard as cluster_guard
from ai_grid_e2e.provider_guards import selector_matches as selector_matches
from ai_grid_e2e.resource_kinds import ResourceKind, by_service


def catalog_items(provider: Provider, service: str, name: str | None) -> list[dict[str, Any]]:
    kind = by_service(service)
    if name is None:
        items = provider.items(service)
    elif kind.named_lookup:
        items = [
            item
            for item in provider.items(service)
            if name in (item.get("id"), item.get("metadata", {}).get("name"))
        ]
        if not items:
            raise NotFoundError(f'{kind.name} "{name}" not found in the provider catalog.')
        if len(items) != 1:
            raise AgError(f"{kind.kind} name/ID is ambiguous in the provider catalog.")
    else:
        if service == "Subscriptions":
            # Created subscriptions get a generated suffix; accept the requested name too.
            from ai_grid_e2e.subscriptions import find_subscription

            response = find_subscription(provider, name)
        else:
            response = provider.call(service, "Get", {"id": name}, optional=True)
        if response is None:
            raise NotFoundError(f'{kind.name} "{name}" not found in the provider catalog.')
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
    if (
        name is not None
        and not kind.named_lookup
        and service != "Subscriptions"
        and items[0]["id"] != name
    ):
        raise AgError("Provider returned a different resource than requested.")
    return items


def cluster_items(
    provider: Provider, name: str | None = None, *, cluster_type: str | None = None
) -> list[dict[str, Any]]:
    """Read CPA cluster inventory, optionally selecting serving-role capabilities."""
    roles = {
        "ingress": {"ingress", "combined"},
        "inference": {"inference", "combined"},
        "combined": {"combined"},
    }
    if cluster_type is not None and cluster_type not in roles:
        raise AgError("Cluster type must be ingress, inference or combined.")
    items = catalog_items(provider, "Clusters", name)
    if cluster_type is None:
        return items
    return [
        item
        for item in items
        if item.get("metadata", {}).get("labels", {}).get("ai-grid/role") in roles[cluster_type]
    ]


def check_protected(kind: ResourceKind, *names: Any) -> None:
    """Refuse when any current or resulting name/ID is protected for this kind."""
    if kind.protection and any(
        isinstance(name, str) and is_protected(kind.protection, name) for name in names
    ):
        raise AgError(f"Seeded/shared {kind.plural} are protected.")


@dataclass(frozen=True)
class PatchPlan:
    service: str
    current: dict[str, Any]
    updated: dict[str, Any]
    mask: str
    disruptive: bool
    warnings: tuple[str, ...] = ()


def plan_patch(provider: Provider, service: str, name: str, patch: Any) -> PatchPlan:
    kind = by_service(service)
    if not kind.patchable:
        raise AgError("Unsupported patch resource.")
    current = catalog_items(provider, service, name)[0]
    check_protected(kind, current["id"], current.get("metadata", {}).get("name"))
    updated, mask = prepare(kind, current, patch)
    if "metadata.name" in mask.split(","):
        new_name = updated.get("metadata", {}).get("name")
        if kind.name_rule:
            kind.name_rule(new_name)
        check_protected(kind, new_name)
    disruptive = bool(kind.guard and kind.guard(provider, current, updated, patch))
    if kind.normalize:
        kind.normalize(current, updated, patch)
    paths = mask.split(",")
    warnings = tuple(note for path, note in kind.impact.items() if path in paths)
    return PatchPlan(service, current, updated, mask, disruptive, warnings)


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
