"""Preview, provision, and remove realm-local users without resetting existing passwords."""

import copy
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.groups import group_definitions
from ai_grid_e2e.keycloak.realm import (
    ORGANIZATION_CLAIMS,
    RealmOptions,
    broker_mappers,
    check_mapper,
    effective_mappers,
    normalized,
    one,
    realm_path,
)
from ai_grid_e2e.keycloak.roles import BROKER_ROLES, client_roles, verify_role_scope
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.ownership import Attribute, OwnershipMarker, require_owned
from ai_grid_e2e.policy import is_protected

USER_MARKER = OwnershipMarker("user", Attribute("ag_user_owner"))


def validate_group(group: str) -> None:
    if (
        not isinstance(group, str)
        or len(group) > 512
        or any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", segment)
            for segment in group.split("/")
        )
    ):
        raise AgError(
            "Group names must be relative paths of letters, digits, dots, underscores, or hyphens."
        )


@dataclass(frozen=True)
class UserOptions:
    realm: str
    username: str
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    groups: tuple[str, ...] = ()
    verify_test_email: bool = False  # Compatibility field; supplied emails are always verified.
    permanent_password: bool = True
    shared_realm: str = "saas"
    roles: tuple[str, ...] = ()

    def validate(self) -> None:
        if self.permanent_password is not True:
            raise AgError(
                "New user passwords must be permanent; temporary passwords are unsupported."
            )
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", self.realm):
            raise AgError("Provide a valid target --realm name.")
        if is_protected("realm", self.realm, extra=(self.shared_realm,)):
            raise AgError("User operations in administration realms are protected.")
        if (
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@+-]{0,127}", self.username)
            or self.username.casefold().startswith("service-account-")
            or self.username.casefold() in ("admin", "kubeadmin")
        ):
            raise AgError(
                "Choose a regular test username; administration/service accounts are protected."
            )
        if self.email is not None and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", self.email):
            raise AgError("Provide a valid user email address.")
        for group in self.groups:
            validate_group(group)
        if any(role not in ("users", "admins") for role in self.roles):
            raise AgError("Organization roles must be users or admins.")


@dataclass
class UserPlan:
    base: str
    options: UserOptions
    actions: list[str]
    state: dict[str, Any] = field(default_factory=dict, repr=False)
    warnings: list[str] = field(default_factory=list)
    operation: str = "create-user"

    def summary(self) -> dict[str, Any]:
        result = {
            "keycloak_url": self.base,
            "realm": self.options.realm,
            "username": self.options.username,
            "user_id": (self.state.get("user") or {}).get("id"),
            "operation": self.operation,
            "groups": list(self.options.groups),
            "actions": self.actions,
            "warnings": self.warnings,
        }
        if "roles" in self.state:
            result.update(maas_groups=self.state["emitted_groups"], maas_roles=self.state["roles"])
        return result


def native_company_broker(kc: Keycloak, options: UserOptions) -> dict[str, Any]:
    """Validate the company broker's native group/role claims locally."""
    root = realm_path(options.realm)
    broker = one(kc.api(root + "/clients?clientId=saas-broker"), "company broker client")
    if not broker or not broker.get("enabled", True) or broker.get("publicClient", True):
        raise AgError("The company broker client must exist, be enabled, and be confidential.")
    mappers = effective_mappers(kc, root, broker)
    if {normalized(m.get("config", {}).get("claim.name")) for m in mappers} & ORGANIZATION_CLAIMS:
        raise AgError(
            "Company broker must not transport organization identity upstream; "
            "review foreign mappers."
        )
    if any(check_mapper(mappers, spec) for spec in broker_mappers()):
        raise AgError("Company grant transport is incomplete; finish company realm setup first.")
    roles = client_roles(kc, root, broker)
    if any(name not in roles or roles[name].get("composite", False) for name in BROKER_ROLES):
        raise AgError("Company broker requires non-composite users and admins client roles.")
    verify_role_scope(kc, root, broker)
    return broker


def discover_user_groups(kc: Keycloak, options: UserOptions) -> tuple[str, ...]:
    """Offer available company directory groups, regardless of existing memberships."""
    # The interactive picker may run before a username is supplied. Full account
    # validation belongs to plan_user; realm protection applies to discovery too.
    RealmOptions(options.realm, shared_realm=options.shared_realm).validate()
    native_company_broker(kc, options)
    return tuple(sorted(company_directory_groups(kc, options.realm)))


def company_directory_groups(kc: Keycloak, realm: str) -> dict[str, dict[str, Any]]:
    """Map leaf names to definitions, excluding UUID-qualified organization trees."""
    groups: dict[str, dict[str, Any]] = {}
    for path, group in group_definitions(kc, realm).items():
        try:
            uuid.UUID(path.split("/", 1)[0])
        except ValueError:
            pass
        else:
            continue
        name = group["name"]
        validate_group(name)
        if name in groups:
            raise AgError("Multiple directory groups map to the same MaaS group name.")
        groups[name] = group
    return groups


def find_user(kc: Keycloak, realm: str, username: str) -> dict[str, Any] | None:
    result = one(
        kc.all(
            realm_path(realm)
            + "/users?username="
            + enc(username)
            + "&exact=true&briefRepresentation=false"
        ),
        "exact username",
    )
    if result and result.get("username", "").casefold() != username.casefold():
        raise AgError("Keycloak returned a different identity for the exact username lookup.")
    return kc.api(realm_path(realm) + "/users/" + enc(result["id"])) if result else None


def ownership_profile(profile: dict[str, Any]) -> dict[str, Any] | None:
    updated = copy.deepcopy(profile)
    existing = one(
        [a for a in updated.get("attributes", []) if a.get("name") == USER_MARKER.key],
        "user ownership profile attribute",
    )
    if existing:
        if existing.get("multivalued", False) or existing.get("permissions") != {
            "view": ["admin"],
            "edit": ["admin"],
        }:
            raise AgError("User ownership profile attribute must be administrator-only.")
        return None
    updated.setdefault("attributes", []).append(
        {
            "name": USER_MARKER.key,
            "displayName": "AG utility ownership",
            "multivalued": False,
            "permissions": {"view": ["admin"], "edit": ["admin"]},
        }
    )
    return updated


def plan_user(kc: Keycloak, options: UserOptions) -> UserPlan:
    options.validate()
    root = realm_path(options.realm)
    realm = kc.api(root)
    if not realm.get("enabled", True):
        raise AgError("Target realm is disabled.")
    user = find_user(kc, options.realm, options.username)
    if user:
        if (
            not user.get("enabled", True)
            or user.get("federationLink")
            or user.get("serviceAccountClientId")
        ):
            raise AgError("Existing account is disabled, externally managed, or a service account.")
        for key, requested in (
            ("email", options.email),
            ("firstName", options.first_name),
            ("lastName", options.last_name),
        ):
            current = user.get(key)
            if key == "email" and isinstance(current, str) and requested is not None:
                current, requested = current.casefold(), requested.casefold()
            if requested is not None and current != requested:
                raise AgError(f"Existing user's {key} differs; identity was not overwritten.")
    if options.email:
        matches = kc.all(
            root + "/users?email=" + enc(options.email) + "&exact=true&briefRepresentation=false"
        )
        if any(u["id"] != (user or {}).get("id") for u in matches):
            raise AgError("Another account already uses the requested email.")
    profile = kc.api(root + "/users/profile")
    verify_email = bool(options.email or (user or {}).get("email"))
    profile_change = ownership_profile(profile) if not user else None
    access: dict[str, Any] = {}
    if options.groups or options.roles:
        broker = native_company_broker(kc, options)
        role_path = "/role-mappings/clients/" + enc(broker["id"])
        assigned = (
            kc.api(root + "/users/" + enc(user["id"]) + role_path + "/composite") if user else []
        )
        assigned_names = {role["name"] for role in assigned}
        definitions = client_roles(kc, root, broker)
        selected_roles = set(options.roles or ("users",))
        access = {
            "roles": sorted(assigned_names | selected_roles),
            "role_assignments": [
                definitions[name] for name in sorted(selected_roles - assigned_names)
            ],
            "role_path": role_path,
        }
    memberships: list[dict[str, Any]] = []
    missing_definitions: list[str] = []
    if options.groups:
        available = company_directory_groups(kc, options.realm)
        current = (
            {group["id"] for group in kc.all(root + "/users/" + enc(user["id"]) + "/groups")}
            if user
            else set()
        )
        for name in options.groups:
            if name not in available:
                missing_definitions.append(name)
            elif available[name]["id"] not in current:
                memberships.append(available[name])
    if access:
        existing_groups = kc.all(root + "/users/" + enc(user["id"]) + "/groups") if user else []
        access["emitted_groups"] = sorted(
            {g["name"] for g in existing_groups} | set(options.groups)
        )
    actions = []
    if profile_change:
        actions.append("Declare administrator-only utility user ownership attribute")
    if not user:
        actions.append("Create user " + options.username + " with an initial password")
    if (
        user
        and verify_email
        and (
            not user.get("emailVerified", False)
            or "VERIFY_EMAIL" in user.get("requiredActions", [])
        )
    ):
        actions.append("Mark user's email as verified")
    for group in memberships:
        actions.append("Join realm group " + group["name"])
    if access.get("role_assignments"):
        actions.append("Assign saas-broker client roles")
    warnings = (
        [
            "MaaS access requires a fresh broker login and matching subscriptions/policies. "
            "No brokered shared-realm account is created here."
        ]
        if options.groups or options.roles
        else []
    )
    if missing_definitions:
        raise AgError(
            "Group definitions are missing in this realm: " + ", ".join(missing_definitions)
        )
    return UserPlan(
        kc.base,
        options,
        actions,
        {"user": user, "profile_change": profile_change, "memberships": memberships, **access},
        warnings,
    )


def apply_user(
    kc: Keycloak, options: UserOptions, *, password: str | None = None
) -> dict[str, Any]:
    plan = plan_user(kc, options)
    root = realm_path(options.realm)
    if not plan.state["user"] and not password:
        raise AgError("A new user requires a password through a hidden prompt or --password-env.")
    try:
        if not plan.state["user"]:
            if plan.state["profile_change"]:
                kc.api(root + "/users/profile", "PUT", plan.state["profile_change"])
            body: dict[str, Any] = {
                "username": options.username,
                "enabled": True,
                "emailVerified": bool(options.email),
                "requiredActions": [],
                "credentials": [
                    {
                        "type": "password",
                        "value": password,
                        "temporary": False,
                    }
                ],
            }
            USER_MARKER.stamp(body)
            for key, value in (
                ("email", options.email),
                ("firstName", options.first_name),
                ("lastName", options.last_name),
            ):
                if value is not None:
                    body[key] = value
            kc.api(root + "/users", "POST", body)
        else:
            update: dict[str, Any] = {}
            verify_email = bool(options.email or plan.state["user"].get("email"))
            if verify_email and not plan.state["user"].get("emailVerified", False):
                update["emailVerified"] = True
            if verify_email and "VERIFY_EMAIL" in plan.state["user"].get("requiredActions", []):
                update["requiredActions"] = [
                    action
                    for action in plan.state["user"]["requiredActions"]
                    if action != "VERIFY_EMAIL"
                ]
            if update:
                kc.api(root + "/users/" + enc(plan.state["user"]["id"]), "PUT", update)
        user = find_user(kc, options.realm, options.username)
        if not user:
            raise AgError("User is absent after creation.")
        if not plan.state["user"] and not is_owned(user):
            raise AgError("User ownership marker was not retained; inspect user-profile settings.")
        for group in plan.state["memberships"]:
            kc.api(root + "/users/" + enc(user["id"]) + "/groups/" + enc(group["id"]), "PUT")
        if plan.state.get("role_assignments"):
            kc.api(
                root + "/users/" + enc(user["id"]) + plan.state["role_path"],
                "POST",
                plan.state["role_assignments"],
            )
        verified = plan_user(kc, options)
        if verified.actions:
            raise AgError("Stored user configuration did not converge.")
        return {"status": "configured", **verified.summary()}
    except AgError as error:
        raise AgError(
            f"{error} User creation may be partial; preview before retrying. "
            "Existing passwords are never reset."
        ) from None


def is_owned(user: dict[str, Any]) -> bool:
    return USER_MARKER.owns(user)


def plan_user_removal(
    kc: Keycloak, options: UserOptions, *, allow_unmanaged: bool = False
) -> UserPlan:
    options.validate()
    kc.api(realm_path(options.realm))
    user = find_user(kc, options.realm, options.username)
    plan = UserPlan(kc.base, options, [], {"user": user}, operation="remove-user")
    if not user:
        return plan
    if user.get("serviceAccountClientId") or user.get("federationLink"):
        raise AgError("Service accounts and externally managed users are protected.")
    plan.warnings.extend(require_owned(is_owned(user), "user", allow_unmanaged=allow_unmanaged))
    plan.actions.append(
        "Delete user "
        + options.realm
        + "/"
        + options.username
        + " and its local memberships/sessions"
    )
    plan.warnings.append(
        "Other realm accounts, brokered accounts, issued API keys, "
        "and external grants are not deleted."
    )
    return plan


def remove_user(
    kc: Keycloak, options: UserOptions, *, allow_unmanaged: bool = False
) -> dict[str, Any]:
    plan = plan_user_removal(kc, options, allow_unmanaged=allow_unmanaged)
    if plan.actions:
        path = realm_path(options.realm) + "/users/" + enc(plan.state["user"]["id"])
        kc.api(path, "DELETE", optional=True)
        if kc.api(path, optional=True) is not None:
            raise AgError("User remains after deletion; cleanup is incomplete.")
    return {"status": "removed", **plan.summary(), "actions": [], "completed_actions": plan.actions}


@dataclass(frozen=True)
class UserPatchState:
    """Preview snapshot of the directory objects needed to apply a user patch."""

    path: str
    current: dict[str, Any] = field(repr=False)
    memberships: list[dict[str, Any]] = field(repr=False)
    definitions: dict[str, dict[str, Any]] = field(repr=False)
    role_path: str
    existing_roles: list[dict[str, Any]] = field(repr=False)
    definitions_roles: dict[str, dict[str, Any]] = field(repr=False)


@dataclass(frozen=True)
class UserPatchPlan:
    """Private directory snapshot; summaries omit user attributes and patch values."""

    base: str
    options: UserOptions
    patch: dict[str, Any] = field(repr=False)
    state: UserPatchState = field(repr=False)

    def summary(self) -> dict[str, Any]:
        return {
            "realm": self.options.realm,
            "user": self.options.username,
            "fields": sorted(self.patch),
            "status": "preview",
        }


def plan_user_patch(kc: Keycloak, options: UserOptions, patch: Any) -> UserPatchPlan:
    """Validate and preview direct grants/state without writing or prompting."""
    options.validate()
    realm, name, shared_realm = options.realm, options.username, options.shared_realm
    if is_protected("realm", realm, extra=(shared_realm,)):
        raise AgError("Shared/administration realms are protected from user patches.")
    if not isinstance(patch, dict) or not patch or set(patch) - {"enabled", "groups", "roles"}:
        raise AgError("User patch supports enabled, groups and roles only.")
    if "enabled" in patch and type(patch["enabled"]) is not bool:
        raise AgError("enabled must be true or false.")
    for key in ("groups", "roles"):
        if key in patch and (
            not isinstance(patch[key], list)
            or any(not isinstance(v, str) for v in patch[key])
            or len(set(patch[key])) != len(patch[key])
        ):
            raise AgError(f"{key} must be a list of distinct names.")
    patch = copy.deepcopy(patch)
    root = realm_path(realm)
    user = find_user(kc, realm, name)
    if not user:
        raise AgError("User was not found in the selected realm.")
    path = root + "/users/" + enc(user["id"])
    current = kc.api(path)
    memberships = kc.all(path + "/groups") if "groups" in patch else []
    definitions = group_definitions(kc, realm) if "groups" in patch else {}
    if any(g not in definitions for g in patch.get("groups", [])):
        raise AgError("Unknown group path; list realm groups first.")
    role_path = ""
    existing_roles: list[dict[str, Any]] = []
    definitions_roles: dict[str, dict[str, Any]] = {}
    if "roles" in patch:
        if set(patch["roles"]) - {"users", "admins"}:
            raise AgError("Organization roles must be users or admins.")
        brokers = kc.api(root + "/clients?clientId=saas-broker")
        if len(brokers) != 1:
            raise AgError("Expected one saas-broker client in the company realm.")
        definitions_roles = client_roles(kc, root, brokers[0])
        if any(r not in definitions_roles for r in patch["roles"]):
            raise AgError("Broker role definition is missing.")
        role_path = path + "/role-mappings/clients/" + enc(brokers[0]["id"])
        existing_roles = kc.api(role_path)
    return UserPatchPlan(
        kc.base,
        options,
        patch,
        copy.deepcopy(
            UserPatchState(
                path=path,
                current=current,
                memberships=memberships,
                definitions=definitions,
                role_path=role_path,
                existing_roles=existing_roles,
                definitions_roles=definitions_roles,
            )
        ),
    )


def apply_user_patch(kc: Keycloak, plan: UserPatchPlan) -> dict[str, Any]:
    """Recheck the preview, apply diffs once, and verify affected fields.

    Keycloak has no atomic multi-resource version lock. A partial write can remain
    after failure; this function neither retries mutations nor rolls them back.
    """
    if kc.base != plan.base:
        raise AgError("User patch belongs to a different Keycloak deployment.")
    fresh = plan_user_patch(kc, plan.options, plan.patch)
    if fresh.state != plan.state:
        raise AgError(
            "User or grants changed after preview; review a fresh preview before patching."
        )
    patch = fresh.patch
    path = fresh.state.path
    current = fresh.state.current
    memberships = fresh.state.memberships
    definitions = fresh.state.definitions
    role_path = fresh.state.role_path
    existing_roles = fresh.state.existing_roles
    definitions_roles = fresh.state.definitions_roles
    if "enabled" in patch and current.get("enabled") != patch["enabled"]:
        kc.api(path, "PUT", {**current, "enabled": patch["enabled"]})
    if "groups" in patch:
        desired = {definitions[g]["id"] for g in patch["groups"]}
        old = {g["id"] for g in memberships}
        for group_id in sorted(desired - old):
            kc.api(path + "/groups/" + enc(group_id), "PUT")
        for group_id in sorted(old - desired):
            kc.api(path + "/groups/" + enc(group_id), "DELETE")
        if {g["id"] for g in kc.all(path + "/groups")} != desired:
            raise AgError("Group readback differs; inspect before retrying.")
    if role_path:
        old_roles = {r["name"]: r for r in existing_roles if r["name"] in ("users", "admins")}
        desired_roles = set(patch["roles"])
        removed = [v for k, v in old_roles.items() if k not in desired_roles]
        added = [definitions_roles[r] for r in desired_roles - old_roles.keys()]
        if removed:
            kc.api(role_path, "DELETE", removed)
        if added:
            kc.api(role_path, "POST", added)
        if {
            r["name"] for r in kc.api(role_path) if r["name"] in ("users", "admins")
        } != desired_roles:
            raise AgError("Role readback differs; inspect before retrying.")
    if "enabled" in patch and kc.api(path).get("enabled") != patch["enabled"]:
        raise AgError("User enabled-state readback differs.")
    return {**plan.summary(), "status": "saved", "note": "Existing tokens/keys may remain valid."}
