"""Native broker client roles, the groups that grant them, and their token scope."""

from typing import Any

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.transport import Keycloak, enc

BROKER_ROLES = ("users", "admins")


def role_group(path: str) -> str | None:
    """The ``saas-broker`` role a directory group grants: group ``admins`` grants role
    ``admins`` and group ``users`` grants role ``users``. Other groups grant none."""
    return path if path in BROKER_ROLES else None


def find_broker(kc: Keycloak, realm_root: str) -> dict[str, Any] | None:
    clients = kc.api(realm_root + "/clients?clientId=saas-broker")
    if len(clients) > 1:
        raise AgError("Expected one saas-broker client in the company realm.")
    return clients[0] if clients else None


def group_role_path(realm_root: str, group_id: str, broker: dict[str, Any]) -> str:
    return realm_root + "/groups/" + enc(group_id) + "/role-mappings/clients/" + enc(broker["id"])


def group_roles(kc: Keycloak, realm_root: str, group_id: str, broker: dict[str, Any]) -> set[str]:
    """``saas-broker`` roles mapped directly onto a group."""
    return {role["name"] for role in kc.api(group_role_path(realm_root, group_id, broker))}


def require_group_grant(
    kc: Keycloak, realm_root: str, realm: str, group: dict[str, Any], broker: dict[str, Any]
) -> None:
    """A role group must carry its role; membership is what grants it."""
    role = role_group(group["name"])
    if role and role not in group_roles(kc, realm_root, group["id"], broker):
        raise AgError(
            f"Group {group['name']!r} in realm {realm!r} does not grant the saas-broker "
            f"{role!r} role; re-run ag create realm {realm} (or ag create group {role}) "
            "to add the group's role mapping."
        )


def client_roles(
    kc: Keycloak, realm_root: str, client: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    roles = kc.all(
        realm_root + "/clients/" + enc(client["id"]) + "/roles?briefRepresentation=false"
    )
    return {role["name"]: role for role in roles}


def verify_role_scope(kc: Keycloak, realm_root: str, client: dict[str, Any]) -> None:
    if client.get("fullScopeAllowed", True):
        return
    path = realm_root + "/clients/" + enc(client["id"])
    allowed = kc.all(path + "/scope-mappings/clients/" + enc(client["id"]) + "/composite")
    if not set(BROKER_ROLES).issubset({role["name"] for role in allowed}):
        raise AgError(
            "Broker role scope mappings must allow its users and admins client roles "
            "when Full Scope Allowed is disabled."
        )
