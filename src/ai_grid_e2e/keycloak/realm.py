"""Plan and create company realms following the Keycloak company Admin UI guide."""

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.ownership import INVENTORY, encoded, inventory, new_inventory
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.policy import is_protected

ORG_CLAIM = "https://redhat.com/maas/orgs"
FLAT_ORG_CLAIM = "org_id"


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
    connect_to_grid: bool = False
    shared_realm: str = "saas"
    app_client: str = "tenant-demo"
    organization_alias: str | None = None
    display_name: str | None = None
    idp_alias: str | None = None
    domain: str | None = None
    trust_email: bool | None = None

    @property
    def organization(self) -> str:
        return self.organization_alias or self.name

    @property
    def alias(self) -> str:
        return self.idp_alias or self.name

    def validate(self) -> None:
        for value in (self.name, self.shared_realm, self.organization, self.alias):
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
                raise AgError(
                    "Realm/alias values must use 1–128 letters, digits, "
                    "dots, underscores, or hyphens."
                )
        if is_protected("realm", self.name, extra=(self.shared_realm,)):
            raise AgError(
                "Administration, shared and seeded realms are protected; choose a company realm."
            )
        if self.domain:
            labels = self.domain.split(".")
            if (
                len(self.domain) > 253
                or len(labels) < 2
                or any(
                    not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                    for label in labels
                )
            ):
                raise AgError("Organization domain must be a DNS domain such as company.test.")
        if not self.connect_to_grid and any(
            (
                self.organization_alias,
                self.display_name,
                self.idp_alias,
                self.domain,
                self.trust_email is not None,
            )
        ):
            raise AgError("Organization/IdP options belong to ag create organization.")


@dataclass
class RealmPlan:
    options: RealmOptions
    base: str
    actions: list[str]
    state: dict[str, Any] = field(default_factory=dict, repr=False)

    def summary(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "keycloak_url": self.base,
            "realm": self.options.name,
            "connect_to_grid": self.options.connect_to_grid,
            "actions": self.actions,
        }
        if self.options.connect_to_grid:
            result.update(
                {
                    "identity_contract": "flat"
                    if self.state["claim_name"] == FLAT_ORG_CLAIM
                    else "legacy",
                    "shared_realm": self.options.shared_realm,
                    "organization_alias": self.options.organization,
                    "organization_id": (self.state.get("organization") or {}).get("id"),
                    "idp_alias": self.options.alias,
                    "domain": self.options.domain,
                    "broker_client": "saas-broker",
                    "grant_source": "native"
                    if self.state["claim_name"] == FLAT_ORG_CLAIM
                    else "attributes",
                    "trust_email": (self.state.get("provider") or {}).get(
                        "trustEmail", bool(self.options.trust_email)
                    ),
                    "broker_redirect_uri": self.state["callback"],
                    "company_issuer": self.state["issuer"],
                    "discovery_url": self.state["issuer"] + "/.well-known/openid-configuration",
                    "existing_portal_redirect_uris": self.state["portal_redirects"],
                }
            )
        return result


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


def profile_update(profile: dict[str, Any], claim_name: str = ORG_CLAIM) -> dict[str, Any] | None:
    """Declare only legacy company grant attributes; native grants need no profile fields."""
    if claim_name == FLAT_ORG_CLAIM:
        return None
    updated = copy.deepcopy(profile)
    for name, multi in (("maas_groups", True), ("maas_orgs_json", False)):
        attr = one([a for a in updated.get("attributes", []) if a.get("name") == name], name)
        if attr:
            if (
                attr.get("multivalued", False) != multi
                or attr.get("permissions", {}).get("edit") != ["admin"]
                or attr.get("permissions", {}).get("view") != ["admin"]
            ):
                raise AgError(
                    f"Profile attribute {name} must be administrator-only "
                    "with the documented cardinality."
                )
        else:
            updated.setdefault("attributes", []).append(
                {
                    "name": name,
                    "displayName": name,
                    "multivalued": multi,
                    "permissions": {"view": ["admin"], "edit": ["admin"]},
                }
            )
    return updated if updated != profile else None


def mapper_specs(
    claim_name: str,
    alias: str,
    organization: dict[str, Any] | None = None,
    *,
    native: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    upstream: list[dict[str, Any]] = []
    importers: list[dict[str, Any]] = []
    attributes = [("maas_groups", "groups", "true")]
    attributes += (
        [("maas_roles", "roles", "true")]
        if claim_name == FLAT_ORG_CLAIM
        else [("maas_orgs_json", claim_name, "false")]
    )
    for attribute, claim, multi in attributes:
        upstream.append(
            {
                "name": attribute,
                "protocol": "openid-connect",
                "protocolMapper": "oidc-usermodel-attribute-mapper",
                "config": {
                    "user.attribute": attribute,
                    "claim.name": claim,
                    "jsonType.label": "String",
                    "multivalued": multi,
                    "id.token.claim": "true",
                    "userinfo.token.claim": "true",
                    "access.token.claim": "false",
                },
            }
        )
        importers.append(
            {
                "name": attribute,
                "identityProviderAlias": alias,
                "identityProviderMapper": "oidc-user-attribute-idp-mapper",
                "config": {"syncMode": "FORCE", "claim": claim, "user.attribute": attribute},
            }
        )
    if claim_name == FLAT_ORG_CLAIM:
        for attribute, value in (
            ("maas_org_id", (organization or {}).get("id", "assigned-on-creation")),
            ("maas_org_name", (organization or {}).get("name", "assigned-on-creation")),
        ):
            importers.append(
                {
                    "name": attribute,
                    "identityProviderAlias": alias,
                    "identityProviderMapper": "hardcoded-attribute-idp-mapper",
                    "config": {
                        "syncMode": "FORCE",
                        "attribute": attribute,
                        "attribute.value": value,
                    },
                }
            )
    if native and claim_name == FLAT_ORG_CLAIM:
        upstream[0]["protocolMapper"] = "oidc-group-membership-mapper"
        upstream[0]["config"] = {
            key: value
            for key, value in upstream[0]["config"].items()
            if key not in ("user.attribute", "jsonType.label", "multivalued")
        }
        upstream[0]["config"]["full.path"] = "false"
        upstream[1]["protocolMapper"] = "oidc-usermodel-client-role-mapper"
        upstream[1]["config"].pop("user.attribute")
        upstream[1]["config"].update(
            {
                "usermodel.clientRoleMapping.clientId": "saas-broker",
                "usermodel.clientRoleMapping.rolePrefix": "",
            }
        )
    return upstream, importers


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


def shared_contract(kc: Keycloak, options: RealmOptions) -> tuple[str, list[str]]:
    root = realm_path(options.shared_realm)
    shared = kc.api(root)
    if not shared.get("enabled", True) or not shared.get("organizationsEnabled"):
        raise AgError("Shared realm must exist, be enabled, and have Organizations enabled.")
    app = one(
        kc.api(root + "/clients?clientId=" + enc(options.app_client)), "shared application client"
    )
    if not app or not app.get("enabled", True):
        raise AgError("The shared MaaS application client must already exist and be enabled.")
    mappers = effective_mappers(kc, root, app)
    org = one(
        [
            m
            for m in mappers
            if normalized(m.get("config", {}).get("claim.name")) in (ORG_CLAIM, FLAT_ORG_CLAIM)
        ],
        "final organization mapper",
    )
    if not org:
        raise AgError("The shared application lacks its final MaaS organization mapper.")
    claim_name: str = org["config"]["claim.name"]
    final, _ = mapper_specs(claim_name, options.alias)
    if claim_name == FLAT_ORG_CLAIM:
        verify_shared_profile(kc, options.shared_realm)
        for attribute, claim in (("maas_org_id", "org_id"), ("maas_org_name", "org_name")):
            final.append(
                {
                    "name": attribute,
                    "protocolMapper": "oidc-usermodel-attribute-mapper",
                    "config": {
                        "user.attribute": attribute,
                        "claim.name": claim,
                        "jsonType.label": "String",
                        "multivalued": "false",
                        "id.token.claim": "true",
                        "userinfo.token.claim": "true",
                    },
                }
            )
    for mapper in final:
        mapper["config"]["access.token.claim"] = "true"
        if mapper["config"]["user.attribute"] == "maas_orgs_json":
            mapper["config"]["jsonType.label"] = "JSON"
        # Final mappers may omit ID-token/userinfo flags; require access-token behavior.
        if claim_name != FLAT_ORG_CLAIM:
            mapper["config"].pop("id.token.claim")
            mapper["config"].pop("userinfo.token.claim")
    final += [
        {
            "name": "MaaS audience",
            "protocolMapper": "oidc-audience-mapper",
            "config": {
                "included.client.audience": options.app_client,
                "access.token.claim": "true",
            },
        },
        {
            "name": "MaaS access token purpose",
            "protocolMapper": "oidc-hardcoded-claim-mapper",
            "config": {
                "claim.name": "token_use",
                "claim.value": "access",
                "jsonType.label": "String",
                "access.token.claim": "true",
            },
        },
    ]
    for spec in final:
        if spec["protocolMapper"] == "oidc-audience-mapper":
            found = [
                m
                for m in mappers
                if m.get("protocolMapper") == "oidc-audience-mapper"
                and m.get("config", {}).get("included.client.audience") == options.app_client
            ]
            if not found or any(
                m.get("config", {}).get("access.token.claim") != "true" for m in found
            ):
                raise AgError("Shared application lacks its MaaS access-token audience mapper.")
        elif check_mapper(mappers, spec):
            raise AgError(
                "Shared application lacks required MaaS token mappers; configure it separately."
            )
    if claim_name == FLAT_ORG_CLAIM:
        return claim_name, app.get("redirectUris", [])
    # Preserve the exact escaping used by the running broker importer when one is available.
    claims = set()
    for provider in kc.api(root + "/identity-provider/instances"):
        path = root + "/identity-provider/instances/" + enc(provider["alias"]) + "/mappers"
        for mapper in kc.api(path):
            cfg = mapper.get("config", {})
            if (
                cfg.get("user.attribute") == "maas_orgs_json"
                and normalized(cfg.get("claim")) == ORG_CLAIM
            ):
                claims.add(cfg["claim"])
    if len(claims) > 1:
        raise AgError(
            "Existing organization importers use different claim escaping; "
            "review before adding a company."
        )
    return next(iter(claims), claim_name), app.get("redirectUris", [])


def plan_connection(kc: Keycloak, options: RealmOptions) -> RealmPlan:
    options.validate()
    company = realm_path(options.name)
    realm = kc.api(company, optional=True)
    owned = inventory(realm, options.name) if realm else None
    if owned and owned["shared_realm"] != options.shared_realm:
        raise AgError("This realm's utility inventory uses a different shared realm.")
    if realm and not realm.get("enabled", True):
        raise AgError("Existing company realm is disabled; it was not modified.")
    actions = [] if realm else ["Create company realm " + options.name]
    plan = RealmPlan(options, kc.base, actions, {"realm": realm})
    return plan


def plan_realm(kc: Keycloak, options: RealmOptions) -> RealmPlan:
    """Plan only a realm. Organization/broker connections have a separate lifecycle."""
    if options.connect_to_grid:
        raise AgError("Create the realm first, then use ag create organization --realm REALM.")
    return plan_connection(kc, options)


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
