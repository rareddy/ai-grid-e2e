"""Native broker client roles and their effective token scope."""

from typing import Any

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.transport import Keycloak, enc

BROKER_ROLES = ("users", "admins")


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
