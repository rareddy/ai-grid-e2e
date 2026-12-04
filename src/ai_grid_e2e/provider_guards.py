"""Provider-backed safety checks for patches that can move or withdraw serving capacity."""

from typing import Any

from ai_grid_e2e import identity_providers
from ai_grid_e2e.errors import AgError, ContractError
from ai_grid_e2e.models import placement_clusters
from ai_grid_e2e.policy import is_protected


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


def model_patch_guard(
    provider: Any, current: dict[str, Any], updated: dict[str, Any], patch: dict[str, Any]
) -> bool:
    """Placement changes must name eligible inference clusters; never disruptive here."""
    if "placement" in patch.get("spec", {}):
        check_model_placement(provider, updated)
    return False


def cluster_patch_guard(
    provider: Any, current: dict[str, Any], updated: dict[str, Any], patch: dict[str, Any]
) -> bool:
    """Refuse withdrawing deployed capacity; report other capacity changes as disruptive."""
    return cluster_guard(provider, current, updated)


def organization_patch_guard(
    provider: Any, current: dict[str, Any], updated: dict[str, Any], patch: dict[str, Any]
) -> bool:
    """Validate an IdP patch without changing it; never disruptive (see the IdP impact note).

    Only keys the patch supplies are checked against the API's IdP fields, so fields
    read back from CPA are preserved as stored. The merged IdP must still be complete.
    CPA refuses removing an IdP, so it is refused here before the call.
    """
    if "domains" in patch.get("spec", {}) and not updated.get("spec", {}).get("domains"):
        raise AgError(
            "An organization needs at least one domain; CPA finds a user's organization, "
            "and its identity provider, by their email domain."
        )
    if "identityProvider" not in patch.get("spec", {}):
        return False
    patched = patch["spec"]["identityProvider"]
    if patched is None:
        if not current.get("spec", {}).get("identityProvider"):
            raise AgError("Organization has no identity provider to remove.")
        raise AgError("An organization's identity provider cannot be removed; change it instead.")
    identity_providers.check_keys(patched)
    if not patched:
        raise AgError("Provide a nonempty identity provider patch.")
    identity_providers.validate(updated["spec"]["identityProvider"])
    if updated == current:
        raise AgError("The identity provider patch has nothing to change.")
    return False


def organization_patch_normalize(
    current: dict[str, Any], updated: dict[str, Any], patch: dict[str, Any]
) -> None:
    """Normalize added IdPs or supplied fields to CPA's saved representation."""
    if "identityProvider" not in patch.get("spec", {}):
        return
    value = updated.get("spec", {}).get("identityProvider")
    if value:
        name = updated.get("metadata", {}).get("name") or current["metadata"].get("name")
        supplied = (
            patch["spec"]["identityProvider"]
            if current.get("spec", {}).get("identityProvider")
            else None
        )
        updated["spec"]["identityProvider"] = identity_providers.normalize_write(
            value, str(name), supplied
        )
