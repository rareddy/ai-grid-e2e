"""Realm-local group definitions with explicit ownership and safe removal."""

import re
from dataclasses import dataclass, field
from typing import Any

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.ownership import OWNER
from ai_grid_e2e.keycloak.realm import RealmOptions, realm_path
from ai_grid_e2e.keycloak.roles import (
    client_roles,
    find_broker,
    group_role_path,
    group_roles,
    role_group,
)
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.ownership import Attribute, OwnershipMarker, require_owned
from ai_grid_e2e.policy import is_protected

GROUP_MARKER = OwnershipMarker("group", Attribute(OWNER))


def group_definitions(kc: Keycloak, realm: str) -> dict[str, dict[str, Any]]:
    root = realm_path(realm) + "/groups"
    result: dict[str, dict[str, Any]] = {}

    def visit(group: dict[str, Any], parent: str = "") -> None:
        path = parent + group["name"]
        if path in result:
            raise AgError("Ambiguous group path; resolve duplicate definitions first.")
        result[path] = group
        children = group.get("subGroups", [])
        if group.get("subGroupCount", 0) > 0:
            children = kc.all(root + "/" + enc(group["id"]) + "/children?briefRepresentation=false")
        for child in children:
            visit(child, path + "/")

    for group in kc.all(root + "?briefRepresentation=false&populateHierarchy=false"):
        visit(group)
    return result


@dataclass(frozen=True)
class GroupOptions:
    realm: str
    name: str
    shared_realm: str = "saas"

    def validate(self) -> None:
        RealmOptions(self.realm, shared_realm=self.shared_realm).validate()
        if is_protected("realm", self.realm, extra=(self.shared_realm,)):
            raise AgError("Group operations in shared/administration realms are protected.")
        if len(self.name) > 512 or any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", part)
            for part in self.name.split("/")
        ):
            raise AgError("Provide a relative group name/path such as research or team/users.")


@dataclass
class GroupPlan:
    base: str
    options: GroupOptions
    actions: list[str]
    state: dict[str, Any] = field(default_factory=dict, repr=False)
    warnings: list[str] = field(default_factory=list)
    operation: str = "create-group"

    def summary(self) -> dict[str, Any]:
        return {
            "keycloak_url": self.base,
            "operation": self.operation,
            "realm": self.options.realm,
            "group": self.options.name,
            "group_id": (self.state.get("group") or {}).get("id"),
            **({"role": role_group(self.options.name)} if role_group(self.options.name) else {}),
            "actions": self.actions,
            "warnings": self.warnings,
        }


def plan_group(
    kc: Keycloak, options: GroupOptions, *, removing: bool = False, allow_unmanaged: bool = False
) -> GroupPlan:
    options.validate()
    root = realm_path(options.realm)
    realm = kc.api(root)
    if not realm.get("enabled", True):
        raise AgError("Target realm is disabled.")
    definitions = group_definitions(kc, options.realm)
    group = definitions.get(options.name)
    if group:
        group = kc.api(root + "/groups/" + enc(group["id"]))
    parent_name, _, leaf = options.name.rpartition("/")
    parent = definitions.get(parent_name) if parent_name else None
    plan = GroupPlan(
        kc.base,
        options,
        [],
        {"group": group, "parent": parent, "leaf": leaf},
        operation="remove-group" if removing else "create-group",
    )
    if removing:
        if not group:
            return plan
        unmanaged = require_owned(
            GROUP_MARKER.owns(group), "group", allow_unmanaged=allow_unmanaged
        )
        path = root + "/groups/" + enc(group["id"])
        if kc.all(path + "/children?briefRepresentation=false"):
            raise AgError("Group has subgroups; remove empty children explicitly first.")
        if kc.all(path + "/members?briefRepresentation=true"):
            raise AgError("Group has members; remove their memberships before deletion.")
        plan.warnings.extend(unmanaged)
        plan.warnings.append(
            "Deleting a directory group does not revoke MaaS claims, subscriptions, or issued keys."
        )
        plan.actions.append("Delete empty group " + options.realm + "/" + options.name)
    elif not group:
        if parent_name and not parent:
            raise AgError("Parent group does not exist; create it explicitly first.")
        plan.actions.append("Create group " + options.realm + "/" + options.name)
    role = role_group(options.name)
    if role and not removing:
        # Groups admins/users grant the saas-broker role of the same name to their members.
        broker = find_broker(kc, root)
        plan.state["broker"] = broker
        if not (group and broker and role in group_roles(kc, root, group["id"], broker)):
            plan.actions.append(
                f"Grant saas-broker role {role} to group {options.realm}/{options.name}"
            )
    return plan


def grant_group_role(kc: Keycloak, plan: GroupPlan) -> None:
    role = role_group(plan.options.name)
    broker = plan.state.get("broker")
    if not role or not plan.state["group"]:
        return
    root = realm_path(plan.options.realm)
    if broker is None:
        raise AgError(
            f"Realm {plan.options.realm!r} has no saas-broker client; "
            f"group {role!r} cannot grant its role."
        )
    definitions = client_roles(kc, root, broker)
    if role not in definitions:
        raise AgError(f"The saas-broker client has no {role!r} role.")
    kc.api(group_role_path(root, plan.state["group"]["id"], broker), "POST", [definitions[role]])


def apply_group(kc: Keycloak, options: GroupOptions) -> dict[str, Any]:
    plan = plan_group(kc, options)
    if plan.actions and not plan.state["group"]:
        root = realm_path(options.realm) + "/groups"
        parent = plan.state["parent"]
        path = root + "/" + enc(parent["id"]) + "/children" if parent else root
        body: dict[str, Any] = {"name": plan.state["leaf"]}
        marker = GROUP_MARKER.stamp(body)
        kc.api(path, "POST", body)
        plan = plan_group(kc, options)
        if not plan.state["group"] or GROUP_MARKER.token(plan.state["group"]) != marker:
            raise AgError("Group creation did not converge; inspect before retrying.")
    if plan.actions:
        grant_group_role(kc, plan)
        plan = plan_group(kc, options)
    if plan.actions:
        raise AgError("Group configuration did not converge; inspect before retrying.")
    return {"status": "configured", **plan.summary()}


def remove_group(
    kc: Keycloak, options: GroupOptions, *, allow_unmanaged: bool = False
) -> dict[str, Any]:
    plan = plan_group(kc, options, removing=True, allow_unmanaged=allow_unmanaged)
    if plan.actions:
        path = realm_path(options.realm) + "/groups/" + enc(plan.state["group"]["id"])
        kc.api(path, "DELETE", optional=True)
        if kc.api(path, optional=True) is not None:
            raise AgError("Group remains after deletion; cleanup is incomplete.")
    return {"status": "removed", **plan.summary(), "actions": [], "completed_actions": plan.actions}
