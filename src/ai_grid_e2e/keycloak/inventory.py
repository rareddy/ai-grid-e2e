"""Reusable, projected reference-IdP inventory; no CLI or terminal behavior."""

from difflib import get_close_matches
from typing import Any

from ai_grid_e2e.errors import AgError, NotFoundError
from ai_grid_e2e.keycloak.groups import group_definitions
from ai_grid_e2e.keycloak.realm import realm_path
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.keycloak.users import find_user

REALM_FIELDS = ("id", "realm", "displayName", "enabled")
USER_FIELDS = (
    "id",
    "username",
    "email",
    "emailVerified",
    "enabled",
    "firstName",
    "lastName",
)


def _project(item: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    return {key: item[key] for key in fields if key in item}


def _exact(items: list[dict[str, Any]]) -> dict[str, Any]:
    if not items:
        raise NotFoundError("Resource was not found.")
    if len(items) != 1:
        raise AgError("Resource name was ambiguous; use its exact ID.")
    return items[0]


def list_realms(kc: Keycloak) -> list[dict[str, Any]]:
    return [_project(item, REALM_FIELDS) for item in kc.api("/admin/realms")]


def get_realm(kc: Keycloak, name: str) -> dict[str, Any]:
    realms = list_realms(kc)
    matches = [item for item in realms if item.get("realm") == name]
    if not matches:
        raise realm_not_found(name, realms)
    return _exact(matches)


def realm_not_found(name: str, realms: list[dict[str, Any]]) -> AgError:
    known = [str(item.get("realm")) for item in realms]
    similar = get_close_matches(name, known, n=3, cutoff=0.6)
    hint = f" Similar realms: {', '.join(similar)}." if similar else ""
    return AgError(f"Keycloak realm {name!r} was not found.{hint}")


def require_realm(kc: Keycloak, name: str) -> None:
    """Fail clearly when a company realm does not exist, naming similar realms."""
    if kc.api(realm_path(name), optional=True) is not None:
        return
    try:
        realms = list_realms(kc)
    except AgError:
        realms = []  # The credential may read one realm but not list them all.
    raise realm_not_found(name, realms)


def list_users(kc: Keycloak, realm: str) -> list[dict[str, Any]]:
    return [_project(item, USER_FIELDS) for item in kc.all(realm_path(realm) + "/users")]


def get_user(kc: Keycloak, realm: str, name: str) -> dict[str, Any]:
    user = find_user(kc, realm, name)
    result = _project(_exact([user] if user else []), USER_FIELDS)
    root = realm_path(realm)
    path = root + "/users/" + enc(result["id"])
    result["groups"] = [group.get("path") or group["name"] for group in kc.all(path + "/groups")]
    brokers = kc.api(root + "/clients?clientId=saas-broker")
    if len(brokers) == 1:
        # Effective roles, including those granted through the admins/users groups.
        result["roles"] = sorted(
            role["name"]
            for role in kc.api(
                path + "/role-mappings/clients/" + enc(brokers[0]["id"]) + "/composite"
            )
        )
    return result


def list_groups(kc: Keycloak, realm: str) -> list[dict[str, Any]]:
    return [
        {**_project(group, ("id", "name")), "path": path}
        for path, group in group_definitions(kc, realm).items()
    ]


def get_group(kc: Keycloak, realm: str, name: str) -> dict[str, Any]:
    return _exact(
        [group for group in list_groups(kc, realm) if name in (group["path"], group["id"])]
    )
