"""Preview and remove only realm-utility-owned Keycloak resources."""

from dataclasses import dataclass, field
from typing import Any

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.ownership import OWNER, inventory
from ai_grid_e2e.keycloak.realm import RealmOptions, realm_path
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.ownership import require_owned
from ai_grid_e2e.policy import is_protected


@dataclass
class RemovalPlan:
    base: str
    realm: str
    shared_realm: str = "saas"
    operations: list[tuple[str, str, Any, str]] = field(default_factory=list, repr=False)
    retained: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def actions(self) -> list[str]:
        return [description for _, _, _, description in self.operations]

    def summary(self) -> dict[str, Any]:
        return {
            "keycloak_url": self.base,
            "realm": self.realm,
            "shared_realm": self.shared_realm,
            "operation": "remove",
            "actions": self.actions,
            "retained": self.retained,
            "warnings": self.warnings,
        }


def plan_removal(
    kc: Keycloak,
    name: str,
    shared_realm: str = "saas",
    *,
    allow_unmanaged: bool = False,
    organization_alias: str | None = None,
    realm_only: bool = True,
) -> RemovalPlan:
    if not realm_only or organization_alias is not None:
        raise AgError("Realm removal cannot cascade into organizations or IdPs; use CPA.")
    return plan_realm_only_removal(kc, name, shared_realm, allow_unmanaged=allow_unmanaged)


def remove_realm(
    kc: Keycloak,
    name: str,
    shared_realm: str = "saas",
    *,
    allow_unmanaged: bool = False,
    organization_alias: str | None = None,
    realm_only: bool = True,
) -> dict[str, Any]:
    plan = plan_removal(
        kc,
        name,
        shared_realm,
        allow_unmanaged=allow_unmanaged,
        organization_alias=organization_alias,
        realm_only=realm_only,
    )
    completed: list[str] = []
    try:
        for method, path, payload, description in plan.operations:
            kc.api(path, method, payload, optional=method == "DELETE")
            if method == "DELETE":
                if "/organizations/" in path and "/identity-providers/" in path:
                    collection, alias = path.rsplit("/", 1)
                    present = any(p["alias"] == alias for p in kc.api(collection))
                else:
                    present = kc.api(path, optional=True) is not None
                if present:
                    raise AgError("Deleted resource is still present on readback.")
            completed.append(description)
        verified = plan_removal(kc, name, plan.shared_realm, realm_only=realm_only)
        if verified.actions:
            raise AgError("Owned resources remain after removal.")
        return {
            "status": "removed",
            **plan.summary(),
            "actions": [],
            "completed_actions": completed,
        }
    except AgError as error:
        raise AgError(
            f"{error} Removal may be partial ({len(completed)} actions completed). "
            "Ownership inventory is retained until the final step; preview again before retrying."
        ) from None


def plan_realm_only_removal(
    kc: Keycloak,
    name: str,
    shared_realm: str,
    *,
    allow_unmanaged: bool = False,
) -> RemovalPlan:
    """Current CLI contract: a realm deletion never cascades into organizations/IdPs."""
    RealmOptions(name, shared_realm=shared_realm).validate()
    if is_protected("realm", name, extra=(shared_realm,)):
        raise AgError("Administration, shared, and seeded Grid realms are protected from removal.")
    company, root = realm_path(name), realm_path(shared_realm)
    realm = kc.api(company, optional=True)
    owned = inventory(realm, name) if realm else None
    if owned and owned["shared_realm"] != shared_realm:
        raise AgError("Realm inventory uses a different shared realm.")
    if kc.api(root, optional=True):
        issuer = kc.base + "/realms/" + enc(name)
        if any(
            p.get("config", {}).get("issuer") == issuer
            for p in kc.api(root + "/identity-provider/instances")
        ):
            raise AgError("An IdP still uses this realm; remove its organization connection first.")
        from ai_grid_e2e.keycloak.receipts import receipt

        for org in kc.all(root + "/organizations?briefRepresentation=false"):
            record = receipt(org, shared_realm)
            if (record and record["realm"] == name and not record.get("cleaned")) or (
                owned and org.get("attributes", {}).get(OWNER) == [owned["owner"]]
            ):
                raise AgError(
                    "An organization still uses this realm; remove the organization first."
                )
    plan = RemovalPlan(kc.base, name, shared_realm)
    plan.retained.append("All organizations, shared IdPs and the shared realm")
    if realm is None:
        return plan
    plan.warnings.extend(
        require_owned(
            owned is not None,
            "realm",
            allow_unmanaged=allow_unmanaged,
            evidence="utility ownership inventory",
        )
    )
    if owned and not owned["created_realm"] and not allow_unmanaged:
        raise AgError("Realm was reused, not created by the utility; review --allow-unmanaged.")
    plan.warnings.append("Deleting the realm deletes its clients, users, groups and sessions.")
    plan.operations.append(
        ("DELETE", company, None, "Delete company realm " + name + " and its contents")
    )
    return plan
