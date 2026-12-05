"""Plan and create company realms following the Keycloak company Admin UI guide."""

import re
from dataclasses import dataclass, field
from typing import Any

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.ownership import INVENTORY, encoded, inventory, new_inventory
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.policy import is_protected

# Organization identity claims a company broker must never send upstream.
ORGANIZATION_CLAIMS = frozenset({"https://redhat.com/maas/orgs", "org_id", "org_name"})


def realm_path(name: str) -> str:
    return "/admin/realms/" + enc(name)


def one(items: list[dict[str, Any]], label: str) -> dict[str, Any] | None:
    if len(items) > 1:
        raise AgError(f"Multiple matches for {label}; resolve ambiguity before proceeding.")
    return items[0] if items else None


def normalized(value: Any) -> Any:
    return value.replace(r"\.", ".") if isinstance(value, str) else value


@dataclass(frozen=True)
class RealmOptions:
    name: str
    shared_realm: str = "saas"

    def validate(self) -> None:
        for value in (self.name, self.shared_realm):
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
                raise AgError(
                    "Realm/alias values must use 1–128 letters, digits, "
                    "dots, underscores, or hyphens."
                )
        if is_protected("realm", self.name, extra=(self.shared_realm,)):
            raise AgError(
                "Administration, shared and seeded realms are protected; choose a company realm."
            )


@dataclass
class RealmPlan:
    options: RealmOptions
    base: str
    actions: list[str]
    state: dict[str, Any] = field(default_factory=dict, repr=False)

    def summary(self) -> dict[str, Any]:
        return {"keycloak_url": self.base, "realm": self.options.name, "actions": self.actions}


def effective_mappers(kc: Keycloak, root: str, client: dict[str, Any]) -> list[dict[str, Any]]:
    path = root + "/clients/" + enc(client["id"])
    result: list[dict[str, Any]] = kc.api(path + "/protocol-mappers/models")
    for scope in kc.api(path + "/default-client-scopes"):
        result += kc.api(root + "/client-scopes/" + enc(scope["id"]) + "/protocol-mappers/models")
    return result


def check_mapper(
    existing: list[dict[str, Any]],
    desired: dict[str, Any],
    *,
    importer: bool = False,
) -> bool:
    """Return whether missing; reject conflicting claim/attribute mappings."""
    type_key = "identityProviderMapper" if importer else "protocolMapper"
    claim_key = "claim" if importer else "claim.name"
    cfg = desired["config"]

    def setting(key: str, value: Any) -> Any:
        # Keycloak drops the empty prefix when persisting client-role mappers.
        if (
            not importer
            and desired[type_key] == "oidc-usermodel-client-role-mapper"
            and key == "usermodel.clientRoleMapping.rolePrefix"
            and value is None
        ):
            return ""
        return normalized(value)

    attribute = cfg.get("attribute") or cfg.get("user.attribute")
    found = one(
        [
            item
            for item in existing
            if item.get("name") == desired["name"]
            or (
                cfg.get(claim_key) is not None
                and normalized(item.get("config", {}).get(claim_key)) == normalized(cfg[claim_key])
            )
            or (
                importer
                and attribute is not None
                and (
                    item.get("config", {}).get("attribute")
                    or item.get("config", {}).get("user.attribute")
                )
                == attribute
            )
        ],
        "mapper for " + desired["name"],
    )
    if found and (
        found.get(type_key) != desired[type_key]
        or any(
            setting(key, found.get("config", {}).get(key)) != setting(key, value)
            for key, value in cfg.items()
        )
    ):
        raise AgError(
            f"Conflicting mapper for {desired['name']}; existing settings were not changed. "
            "Migrate incompatible transport explicitly before retrying."
        )
    return found is None


def broker_mappers() -> list[dict[str, Any]]:
    """The company ``saas-broker`` client's native group and broker-role claims."""
    tokens = {"id.token.claim": "true", "userinfo.token.claim": "true"}
    tokens["access.token.claim"] = "false"
    return [
        {
            "name": "maas_groups",
            "protocol": "openid-connect",
            "protocolMapper": "oidc-group-membership-mapper",
            "config": {"claim.name": "groups", "full.path": "false", **tokens},
        },
        {
            "name": "maas_roles",
            "protocol": "openid-connect",
            "protocolMapper": "oidc-usermodel-client-role-mapper",
            "config": {
                "claim.name": "roles",
                "jsonType.label": "String",
                "multivalued": "true",
                "usermodel.clientRoleMapping.clientId": "saas-broker",
                "usermodel.clientRoleMapping.rolePrefix": "",
                **tokens,
            },
        },
    ]


def importer_mappers(alias: str, organization: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Shared-realm IdP importers for the organization bound to company IdP ``alias``."""
    importers: list[dict[str, Any]] = [
        {
            "name": attribute,
            "identityProviderAlias": alias,
            "identityProviderMapper": "oidc-user-attribute-idp-mapper",
            "config": {"syncMode": "FORCE", "claim": claim, "user.attribute": attribute},
        }
        for attribute, claim in (("maas_groups", "groups"), ("maas_roles", "roles"))
    ]
    for attribute, value in (
        ("maas_org_id", (organization or {}).get("id", "assigned-on-creation")),
        ("maas_org_name", (organization or {}).get("name", "assigned-on-creation")),
    ):
        importers.append(
            {
                "name": attribute,
                "identityProviderAlias": alias,
                "identityProviderMapper": "hardcoded-attribute-idp-mapper",
                "config": {"syncMode": "FORCE", "attribute": attribute, "attribute.value": value},
            }
        )
    return importers


def verify_shared_profile(kc: Keycloak, shared_realm: str) -> None:
    """Broker organization attributes must not be editable by tenant users."""
    profile = kc.api(realm_path(shared_realm) + "/users/profile")
    for name, multi in (
        ("maas_org_id", False),
        ("maas_org_name", False),
        ("maas_groups", True),
        ("maas_roles", True),
    ):
        attr = one([a for a in profile.get("attributes", []) if a.get("name") == name], name)
        if attr:
            if (
                attr.get("multivalued", False) != multi
                or attr.get("permissions", {}).get("edit") != ["admin"]
                or attr.get("permissions", {}).get("view") != ["admin"]
            ):
                raise AgError(
                    "Shared identity attributes must be administrator-controlled. "
                    f"Platform prerequisite blocked in shared realm {shared_realm!r}: "
                    f"{name!r} requires multivalued={str(multi).lower()}, "
                    "view/edit permissions=[admin]. Contact platform engineering; "
                    "company administrators should not change the shared realm. "
                    "See docs/users.md#shared-realm-prerequisite."
                )
        elif profile.get("unmanagedAttributePolicy") != "ADMIN_EDIT":
            raise AgError(
                "Shared identity attributes need admin-only declarations or ADMIN_EDIT policy. "
                f"Platform prerequisite blocked in shared realm {shared_realm!r}: "
                f"{name!r} is undeclared and unmanagedAttributePolicy is not ADMIN_EDIT. "
                "Contact platform engineering to reconcile the shared identity profile; "
                "company administrators should not change the shared realm. "
                "See docs/users.md#shared-realm-prerequisite."
            )


def plan_realm(kc: Keycloak, options: RealmOptions) -> RealmPlan:
    """Plan only a realm. Organization/broker connections have a separate lifecycle."""
    options.validate()
    realm = kc.api(realm_path(options.name), optional=True)
    owned = inventory(realm, options.name) if realm else None
    if owned and owned["shared_realm"] != options.shared_realm:
        raise AgError("This realm's utility inventory uses a different shared realm.")
    if realm and not realm.get("enabled", True):
        raise AgError("Existing company realm is disabled; it was not modified.")
    actions = [] if realm else ["Create company realm " + options.name]
    return RealmPlan(options, kc.base, actions, {"realm": realm})


def apply_realm(kc: Keycloak, options: RealmOptions) -> dict[str, Any]:
    plan = plan_realm(kc, options)
    created = plan.state["realm"] is None
    if plan.state["realm"] is None:
        owned = new_inventory(options.name, options.shared_realm, created=True)
        kc.api(
            "/admin/realms",
            "POST",
            {
                "realm": options.name,
                "enabled": True,
                "registrationAllowed": False,
                "loginWithEmailAllowed": True,
                "attributes": {INVENTORY: encoded(owned)},
            },
        )
    verified = plan_realm(kc, options)
    if verified.actions:
        raise AgError("Created realm did not converge; preview before retrying.")
    if created and not inventory(verified.state["realm"], options.name):
        raise AgError("Created realm ownership did not persist; inspect before retrying.")
    return {"status": "configured", **verified.summary()}
