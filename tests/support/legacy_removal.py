import copy
from typing import Any

from ai_grid_e2e.errors import AgError as KeycloakError
from ai_grid_e2e.keycloak.ownership import INVENTORY, OWNER, encoded, inventory, new_inventory
from ai_grid_e2e.keycloak.realm import RealmOptions, realm_path
from ai_grid_e2e.keycloak.removal import RemovalPlan, plan_realm_only_removal
from ai_grid_e2e.keycloak.transport import Keycloak, enc


def unmanaged_inventory(
    kc: Keycloak, name: str, shared: str, organization_alias: str | None
) -> dict[str, Any]:
    """Resolve an explicitly selected legacy cleanup scope without writing it."""
    owned = new_inventory(name, shared, created=True)
    owned.update(
        {
            "unmanaged_cleanup": True,
            "selected_providers": [],
            "selected_organizations": [],
            "unlinked_organizations": [],
            "links": [],
        }
    )
    root = realm_path(shared)
    if not kc.api(root, optional=True):
        if organization_alias:
            raise KeycloakError("The selected organization's shared realm does not exist.")
        return owned
    issuer = kc.base + "/realms/" + enc(name)
    providers = kc.api(root + "/identity-provider/instances")
    for provider in providers:
        if provider.get("config", {}).get("issuer") == issuer:
            if provider.get("providerId") != "oidc" or provider.get("config", {}).get(OWNER):
                raise KeycloakError(
                    "Connected IdP has incompatible ownership/type; inspect it before cleanup."
                )
            owned["selected_providers"].append(provider["alias"])
    found_alias = False
    for org in kc.all(root + "/organizations?briefRepresentation=false"):
        links = kc.api(root + "/organizations/" + enc(org["id"]) + "/identity-providers")
        explicit = organization_alias is not None and org.get("alias") == organization_alias
        found_alias |= explicit
        connected = any(p["alias"] in owned["selected_providers"] for p in links)
        if org.get("alias") == name and not explicit and not connected:
            owned["unlinked_organizations"].append(org["alias"])
        if explicit or connected:
            if org.get("attributes", {}).get(OWNER):
                raise KeycloakError(
                    "Connected organization has an existing owner; inspect it before cleanup."
                )
            owned["selected_organizations"].append(org["id"])
            owned["links"] += [
                {"organization_id": org["id"], "idp_alias": p["alias"]}
                for p in links
                if p["alias"] in owned["selected_providers"]
            ]
    if organization_alias and not found_alias:
        raise KeycloakError("The explicitly selected unmanaged organization was not found.")
    return owned


def plan_removal(
    kc: Keycloak,
    name: str,
    shared_realm: str = "saas",
    *,
    allow_unmanaged: bool = False,
    organization_alias: str | None = None,
    realm_only: bool = True,
) -> RemovalPlan:
    if realm_only:
        return plan_realm_only_removal(kc, name, shared_realm, allow_unmanaged=allow_unmanaged)
    RealmOptions(name, shared_realm=shared_realm).validate()
    if name in ("main", "master", "saas", "grid-tenant-1-idp", "grid-tenant-2-idp"):
        raise KeycloakError(
            "Administration, shared, and seeded Grid realms are protected from removal."
        )
    company = realm_path(name)
    realm = kc.api(company, optional=True)
    plan = RemovalPlan(kc.base, name, shared_realm)
    if realm is None:
        # A normal retry after completed removal is a no-op. Do not silently claim
        # completion if an externally deleted realm left marked shared resources.
        if kc.api(realm_path(shared_realm), optional=True):
            organizations = kc.all(
                realm_path(shared_realm) + "/organizations?briefRepresentation=false"
            )
            providers = kc.api(realm_path(shared_realm) + "/identity-provider/instances")
            marks = [o.get("attributes", {}).get(OWNER, []) for o in organizations]
            marks += [[p.get("config", {}).get(OWNER, "")] for p in providers]
            if any(str(mark).startswith(name + ":") for group in marks for mark in group):
                raise KeycloakError(
                    "Realm is absent but owned shared resources remain; inspect ownership."
                )
        return plan
    owned = inventory(realm, name)
    if not owned:
        if not allow_unmanaged:
            raise KeycloakError(
                "Realm has no utility ownership inventory; refusing to delete existing resources. "
                "For an older/manually created realm, review `ag remove realm NAME "
                "--allow-unmanaged` before adding --apply."
            )
        owned = unmanaged_inventory(kc, name, shared_realm, organization_alias)
        plan.operations.append(
            (
                "PUT",
                company,
                {"attributes": {**realm.get("attributes", {}), INVENTORY: encoded(owned)}},
                "Record explicitly selected unmanaged cleanup scope for retry",
            )
        )
    elif organization_alias and not owned.get("unmanaged_cleanup"):
        raise KeycloakError(
            "--organization-alias selects unmanaged cleanup only; this realm already has inventory."
        )
    if owned.get("unmanaged_cleanup"):
        plan.warnings.append(
            "Unmanaged cleanup: ownership could not be established. The selected realm, "
            "IdPs pointing to its exact issuer, and their connected organizations will be deleted."
        )
        for alias in owned.get("unlinked_organizations", []):
            plan.retained.append(
                f"Unlinked organization {alias}; explicitly select --organization-alias {alias} "
                "in the unmanaged preview to include it"
            )
    owner = owned["owner"]
    shared_name = owned["shared_realm"]
    plan.shared_realm = shared_name
    RealmOptions(name, shared_realm=shared_name).validate()
    shared = realm_path(shared_name)
    plan.retained.append(
        f"Shared realm {shared_name} and its existing application/tenant configuration"
    )
    if kc.api(shared, optional=True):
        providers = kc.api(shared + "/identity-provider/instances")
        selected = set(owned.get("selected_providers", []))
        issuer = kc.base + "/realms/" + enc(name)
        if any(
            p["alias"] in selected and p.get("config", {}).get("issuer") != issuer
            for p in providers
        ):
            raise KeycloakError("A selected IdP now points to another issuer; removal is blocked.")
        own_providers = [
            p
            for p in providers
            if p.get("config", {}).get(OWNER) == owner or p["alias"] in selected
        ]
        aliases = {p["alias"] for p in own_providers}
        if (
            any(
                p.get("config", {}).get("issuer") == issuer and p["alias"] not in aliases
                for p in providers
            )
            and owned["created_realm"]
        ):
            raise KeycloakError("An unowned shared IdP still uses this realm; removal is blocked.")
        organizations = kc.all(shared + "/organizations?briefRepresentation=false")
        for org in organizations:
            org_path = shared + "/organizations/" + enc(org["id"])
            links = kc.api(org_path + "/identity-providers")
            is_owned = org.get("attributes", {}).get(OWNER) == [owner] or org["id"] in owned.get(
                "selected_organizations", []
            )
            recorded = {
                link["idp_alias"]
                for link in owned.get("links", [])
                if link["organization_id"] == org["id"]
            }
            if is_owned:
                if any(p["alias"] not in aliases | recorded for p in links):
                    raise KeycloakError(
                        "Owned organization has an unowned IdP; removal is blocked."
                    )
                if kc.all(org_path + "/members"):
                    raise KeycloakError(
                        "Owned organization has members; remove their separately provisioned "
                        "accounts/memberships before realm cleanup."
                    )
            elif any(p["alias"] in aliases - recorded for p in links):
                raise KeycloakError(
                    "Owned IdP is linked to an unowned organization; removal is blocked."
                )
            for link in links:
                if link["alias"] in recorded or (is_owned and link["alias"] in aliases):
                    plan.operations.append(
                        (
                            "DELETE",
                            org_path + "/identity-providers/" + enc(link["alias"]),
                            None,
                            "Unlink company IdP "
                            + link["alias"]
                            + " from organization "
                            + org["alias"],
                        )
                    )
            if is_owned:
                plan.operations.append(
                    ("DELETE", org_path, None, "Delete organization " + org["alias"])
                )
        for provider in providers:
            provider_path = shared + "/identity-provider/instances/" + enc(provider["alias"])
            if provider["alias"] in aliases:
                plan.operations.append(
                    (
                        "DELETE",
                        provider_path,
                        None,
                        "Delete company IdP and its importers " + provider["alias"],
                    )
                )
            else:
                for mapper in kc.api(provider_path + "/mappers"):
                    if mapper.get("config", {}).get(OWNER) == owner:
                        plan.operations.append(
                            (
                                "DELETE",
                                provider_path + "/mappers/" + enc(mapper["id"]),
                                None,
                                "Delete added IdP importer " + mapper["name"],
                            )
                        )
    if owned["created_realm"]:
        plan.warnings.append(
            "Deleting the owned company realm also deletes all of its clients, mappers, "
            "profile settings, users, groups, and sessions, including later additions."
        )
        plan.operations.append(
            ("DELETE", company, None, "Delete company realm " + name + " and its contents")
        )
    else:
        plan.retained.append("Pre-existing company realm and all reused resources")
        for client in kc.api(company + "/clients?clientId=saas-broker"):
            client_path = company + "/clients/" + enc(client["id"])
            if client.get("attributes", {}).get(OWNER) == owner:
                plan.operations.append(
                    ("DELETE", client_path, None, "Delete added saas-broker client")
                )
            else:
                for role in kc.all(client_path + "/roles?briefRepresentation=false"):
                    if role.get("attributes", {}).get(OWNER) != [owner]:
                        continue
                    role_path = client_path + "/roles/" + enc(role["name"])
                    if kc.all(role_path + "/users") or kc.all(role_path + "/groups"):
                        raise KeycloakError(
                            "Added broker client role has assignments; remove them before cleanup."
                        )
                    plan.operations.append(
                        (
                            "DELETE",
                            role_path,
                            None,
                            "Delete added broker client role " + role["name"],
                        )
                    )
                for mapper in kc.api(client_path + "/protocol-mappers/models"):
                    if mapper.get("config", {}).get(OWNER) == owner:
                        plan.operations.append(
                            (
                                "DELETE",
                                client_path + "/protocol-mappers/models/" + enc(mapper["id"]),
                                None,
                                "Delete added company mapper " + mapper["name"],
                            )
                        )
        profile = kc.api(company + "/users/profile")
        updated = copy.deepcopy(profile)
        kept_attributes = [
            a for a in profile.get("attributes", []) if a.get("annotations", {}).get(OWNER) != owner
        ]
        if "attributes" in profile:
            updated["attributes"] = kept_attributes
        if updated != profile:
            plan.operations.append(
                ("PUT", company + "/users/profile", updated, "Remove added MaaS profile attributes")
            )
        plan.retained.append("Utility ownership receipt on the reused realm for repeatable cleanup")
        if plan.operations or not owned.get("cleaned"):
            attributes = dict(realm.get("attributes", {}))
            attributes[INVENTORY] = encoded({**owned, "cleaned": True})
            plan.operations.append(
                (
                    "PUT",
                    company,
                    {"attributes": attributes},
                    "Record completed cleanup on reused realm",
                )
            )
    return plan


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
                    raise KeycloakError("Deleted resource is still present on readback.")
            completed.append(description)
        verified = plan_removal(kc, name, plan.shared_realm, realm_only=realm_only)
        if verified.actions:
            raise KeycloakError("Owned resources remain after removal.")
        return {
            "status": "removed",
            **plan.summary(),
            "actions": [],
            "completed_actions": completed,
        }
    except KeycloakError as error:
        raise KeycloakError(
            f"{error} Removal may be partial ({len(completed)} actions completed). "
            "Ownership inventory is retained until the final step; preview again before retrying."
        ) from None
