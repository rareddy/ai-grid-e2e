"""Provider organization validation and lifecycle operations."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ai_grid_e2e.errors import AgError, ValidationError
from ai_grid_e2e.patching import verify_patch
from ai_grid_e2e.policy import is_protected
from ai_grid_e2e.private_files import locked_file, read_private, write_private
from ai_grid_e2e.provider import Provider


def validate_organization_name(name: str) -> None:
    if (
        not isinstance(name, str)
        or len(name) > 253
        or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in name.split(".")
        )
    ):
        raise ValidationError("CPA organization names must be lowercase DNS names.")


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


class OrganizationInventory:
    """Local creation receipts scoped to CPA endpoint and server-assigned UUID."""

    def __init__(self, directory: Path, origin: str) -> None:
        self.path = directory / (hashlib.sha256(origin.encode()).hexdigest() + ".json")
        self.records: dict[str, Any] = {}
        if self.path.exists() or self.path.is_symlink():
            self.records = read_private(self.path)
            if any(
                not key
                or not isinstance(record, dict)
                or set(record) != {"name", "created"}
                or not isinstance(record["name"], str)
                or record["created"] is not True
                for key, record in self.records.items()
            ):
                raise AgError("Invalid organization ownership inventory; no changes made.")

    def save(self) -> None:
        write_private(self.path, self.records)


def organization_dependencies(provider: Provider, organization: dict[str, Any]) -> None:
    for item in provider.items("Subscriptions"):
        org = item.get("spec", {}).get("organization", {}).get("id")
        if not isinstance(org, str) or not org:
            raise AgError("Invalid subscription organization inventory; cleanup blocked.")
        if org == organization["id"]:
            raise AgError("Organization has subscriptions; remove them first.")
    page = provider.call(
        "Tenants", "ListMembers", {"id": organization["id"], "offset": 0, "limit": 1}
    )
    if not isinstance(page, dict) or not isinstance(page.get("items", []), list):
        raise AgError("Member inventory is unavailable; cleanup blocked.")
    total = page.get("total", len(page.get("items", [])))
    if type(total) is not int or total < 0:
        raise AgError("Invalid member inventory; cleanup blocked.")
    if total or page.get("items"):
        raise AgError("Organization has members; remove memberships before cleanup.")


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
    inventory: OrganizationInventory,
    options: OrganizationOptions,
    *,
    removing: bool = False,
    allow_unmanaged: bool = False,
) -> OrganizationPlan:
    desired = {} if removing else options.desired()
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
    if is_protected("organization", str(name)) or is_protected("organization", options.name):
        raise AgError("System/shared and seeded organizations are protected.")
    if not removing and existing:
        verify_patch(desired, existing, "metadata.name,spec.domains,spec.identityProvider")
    if removing and existing:
        if existing["id"] not in inventory.records and not allow_unmanaged:
            raise AgError(
                "Organization lacks a local CPA creation receipt; review --allow-unmanaged."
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
    return OrganizationPlan(summary, existing, desired)


def apply_organization(
    provider: Provider,
    inventory: OrganizationInventory,
    options: OrganizationOptions,
    *,
    removing: bool = False,
    allow_unmanaged: bool = False,
    expected_version: int | None = None,
) -> dict[str, Any]:
    with locked_file(inventory.path.with_suffix(".lock")):
        inventory = OrganizationInventory(inventory.path.parent, provider.base)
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
            response = provider.call("Tenants", "Create", {"object": desired})
            created = response.get("object", {}) if response else {}
            if not isinstance(created.get("id"), str) or not created["id"]:
                raise AgError("CPA create did not return a UUID; inspect before retrying.")
            inventory.records[created["id"]] = {"name": name, "created": True}
            inventory.save()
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
            inventory.records.pop(target, None)
            inventory.save()
            summary["status"] = "removed"
        else:
            summary["status"] = "absent"
        return summary
