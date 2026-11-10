"""Provider organization validation and lifecycle operations."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ai_grid_e2e.errors import AgError, HttpStatusError
from ai_grid_e2e.ownership import ReceiptStore, require_owned
from ai_grid_e2e.patching import verify_patch
from ai_grid_e2e.policy import is_protected
from ai_grid_e2e.provider import Provider
from ai_grid_e2e.resource_kinds import validate_organization_name


def identity_provider(value: dict[str, Any], title: str) -> dict[str, Any]:
    allowed = {
        "clientId",
        "clientSecretSecretName",
        "issuer",
        "authorizationUrl",
        "tokenUrl",
        "defaultScopes",
        "userInfoUrl",
        "jwksUrl",
        "logoutUrl",
        "validateSignature",
    }
    if (
        not isinstance(value, dict)
        or set(value) - {"title", "description", "enabled", "config"}
        or not isinstance(value.get("config"), dict)
        or set(value["config"]) - allowed
    ):
        raise AgError("Invalid CPA IdP fields; provide Secret references, never secret values.")
    config = value["config"]
    for field in (
        "clientId",
        "clientSecretSecretName",
        "issuer",
        "authorizationUrl",
        "tokenUrl",
        "jwksUrl",
    ):
        if not isinstance(config.get(field), str) or not config[field].strip():
            raise AgError(f"CPA IdP configuration requires {field}.")
    for field in ("issuer", "authorizationUrl", "tokenUrl", "jwksUrl", "userInfoUrl", "logoutUrl"):
        if config.get(field):
            url = urlsplit(config[field])
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username
                or url.password
                or url.query
                or url.fragment
            ):
                raise AgError("OIDC URLs must use HTTPS without credentials, query or fragment.")
    value.setdefault("title", title)
    value.setdefault("enabled", True)
    config.setdefault("defaultScopes", "openid profile email")
    config.setdefault("validateSignature", True)
    return value


def organization_receipts(directory: Path, origin: str) -> ReceiptStore:
    """Local creation receipts scoped to the CPA endpoint, keyed by server UUID."""
    return ReceiptStore(directory, (origin,), label="organization", fields=("name",))


def organization_dependencies(provider: Provider, organization: dict[str, Any]) -> None:
    """Check Grid dependencies; external IdP users/groups have independent lifetimes."""
    for item in provider.items("Subscriptions"):
        org = item.get("spec", {}).get("organization", {}).get("id")
        if not isinstance(org, str) or not org:
            raise AgError("Invalid subscription organization inventory; cleanup blocked.")
        if org == organization["id"]:
            raise AgError("Organization has subscriptions; remove them first.")


@dataclass(frozen=True)
class OrganizationOptions:
    name: str
    domains: tuple[str, ...] = ()
    identity: dict[str, Any] | None = None

    def desired(self) -> dict[str, Any]:
        validate_organization_name(self.name)
        result: dict[str, Any] = {
            "metadata": {"name": self.name},
            "spec": {"domains": list(self.domains)},
        }
        if self.identity:
            from copy import deepcopy

            result["spec"]["identityProvider"] = identity_provider(
                deepcopy(self.identity), self.name
            )
        return result


@dataclass(frozen=True)
class OrganizationPlan:
    summary: dict[str, Any]
    existing: dict[str, Any] | None
    desired: dict[str, Any]


def plan_organization(
    provider: Provider,
    inventory: ReceiptStore,
    options: OrganizationOptions,
    *,
    removing: bool = False,
    allow_unmanaged: bool = False,
) -> OrganizationPlan:
    desired = {} if removing else options.desired()
    warnings: list[str] = []
    matches = [
        item
        for item in provider.items("Tenants")
        if options.name in (item.get("id"), item.get("metadata", {}).get("name"))
    ]
    if len(matches) > 1:
        raise AgError("Organization name/UUID is ambiguous.")
    existing = None
    if matches:
        response = provider.call("Tenants", "Get", {"id": matches[0]["id"]})
        existing = response.get("object") if response else None
        if not existing or existing.get("id") != matches[0]["id"]:
            raise AgError("CPA did not verify the selected organization UUID.")
    target = existing["id"] if existing else options.name
    name = existing.get("metadata", {}).get("name", "") if existing else options.name
    if any(is_protected("organization", value) for value in (str(name), options.name, target)):
        raise AgError("System/shared and seeded organizations are protected.")
    if not removing and existing:
        verify_patch(desired, existing, "metadata.name,spec.domains,spec.identityProvider")
    if removing and existing:
        warnings = require_owned(
            inventory.owned(existing),
            "organization",
            allow_unmanaged=allow_unmanaged,
            evidence="creation receipt",
        )
        version = existing.get("metadata", {}).get("version")
        if type(version) is not int or version < 1:
            raise AgError("Organization has no usable CPA version; refusing unlocked deletion.")
        organization_dependencies(provider, existing)
    summary = {
        "status": "preview",
        "operation": ("remove" if removing else "create") + "-organization",
        "organization": name,
        "organization_id": existing["id"] if existing else None,
        "provider_url": provider.base,
        "confirmation_target": target if removing else None,
        "identity_provider": bool(desired.get("spec", {}).get("identityProvider"))
        if not removing
        else None,
    }
    if removing and existing and warnings:
        summary["warnings"] = warnings
    return OrganizationPlan(summary, existing, desired)


def apply_organization(
    provider: Provider,
    inventory: ReceiptStore,
    options: OrganizationOptions,
    *,
    removing: bool = False,
    allow_unmanaged: bool = False,
    expected_version: int | None = None,
) -> dict[str, Any]:
    with inventory.locked():
        plan = plan_organization(
            provider, inventory, options, removing=removing, allow_unmanaged=allow_unmanaged
        )
        existing, desired, summary = plan.existing, plan.desired, dict(plan.summary)
        creating = not removing
        target = summary["confirmation_target"] if removing else options.name
        name = summary["organization"]
        if expected_version is not None and (
            not existing or existing["metadata"]["version"] != expected_version
        ):
            raise AgError("Organization changed after preview; review a fresh preview.")
        if creating and not existing:
            try:
                response = provider.call("Tenants", "Create", {"object": desired})
            except HttpStatusError as error:
                if error.status_code != 404 or not desired.get("spec", {}).get("identityProvider"):
                    raise
                raise HttpStatusError(
                    "Provider Tenants/Create failed (HTTP 404). Check the broker Secret reference "
                    "in CPA's AI_GRID_IDP_SECRET_NAMESPACE (required key: client-secret), "
                    "the IdP prerequisites and deployed Tenants/Create support. "
                    "Response omitted; creation was not retried. Inspect organizations "
                    "before retrying; partial state may remain.",
                    service=error.service,
                    status_code=error.status_code,
                    product_code=error.product_code,
                    headers=error.headers,
                ) from None
            created = response.get("object", {}) if response else {}
            if not isinstance(created.get("id"), str) or not created["id"]:
                raise AgError("CPA create did not return a UUID; inspect before retrying.")
            inventory.record({"id": created["id"], "name": name})
            verified = provider.call("Tenants", "Get", {"id": created["id"]})
            if not verified or verified.get("object", {}).get("id") != created["id"]:
                raise AgError("Created organization UUID was not verified.")
            verify_patch(
                desired, verified["object"], "metadata.name,spec.domains,spec.identityProvider"
            )
            summary.update(status="saved", organization_id=created["id"])
        elif creating:
            summary["status"] = "unchanged"
        elif existing:
            current = provider.call("Tenants", "Get", {"id": target})
            if not current or current.get("object") != existing:
                raise AgError("Organization changed after preview; retry.")
            organization_dependencies(provider, existing)
            provider.call(
                "Tenants", "Delete", {"id": target, "version": existing["metadata"]["version"]}
            )
            if provider.call("Tenants", "Get", {"id": target}, optional=True) is not None:
                raise AgError("Organization still exists after CPA deletion.")
            inventory.discard(target)
            summary["status"] = "removed"
        else:
            summary["status"] = "absent"
        return summary
