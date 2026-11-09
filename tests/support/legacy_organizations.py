"""Organization onboarding and cleanup, independent of company realm lifetime."""

import copy
import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from ai_grid_e2e.errors import AgError as KeycloakError
from ai_grid_e2e.keycloak.ownership import OWNER, encoded, inventory
from ai_grid_e2e.keycloak.realm import (
    FLAT_ORG_CLAIM,
    RealmOptions,
    check_mapper,
    mapper_specs,
    one,
    profile_update,
    realm_path,
    shared_contract,
)
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.provider import Provider
from tests.support.legacy_realm import plan_connection

RECEIPT = "ai-grid-e2e.organization"
PROTECTED = {"master", "saas", "main", "grid-tenant-1", "grid-tenant-2"}


@dataclass(frozen=True)
class OrganizationOptions:
    name: str
    realm: str | None = None
    idp_alias: str | None = None
    shared_realm: str = "saas"
    app_client: str = "tenant-demo"
    display_name: str | None = None
    domain: str | None = None
    trust_email: bool | None = None

    @property
    def alias(self) -> str:
        return self.idp_alias or self.name

    def connection(self) -> RealmOptions:
        return RealmOptions(
            self.realm or "qe-external-identity",
            connect_to_grid=True,
            shared_realm=self.shared_realm,
            app_client=self.app_client,
            organization_alias=self.name,
            idp_alias=self.alias,
            display_name=self.display_name,
            domain=self.domain,
            trust_email=self.trust_email,
        )

    def validate(self, *, removing: bool = False) -> None:
        if not self.name.strip() or len(self.name) > 253:
            raise KeycloakError("Provide an exact organization name, alias or ID.")
        if removing:
            return
        if self.name.lower() in PROTECTED:
            raise KeycloakError(
                "Choose a company organization distinct from protected system/seeded names."
            )
        self.connection().validate()
        if not self.realm and not self.idp_alias:
            raise KeycloakError("Provide an existing --realm or an existing --idp-alias.")
        if self.realm in PROTECTED or self.realm == self.shared_realm:
            raise KeycloakError("System/shared realms cannot be company identity sources.")


@dataclass
class OrganizationPlan:
    options: OrganizationOptions
    base: str
    actions: list[str]
    state: dict[str, Any] = field(default_factory=dict, repr=False)
    operations: list[tuple[str, str, Any, str]] = field(default_factory=list, repr=False)
    retained: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        org = self.state.get("organization") or {}
        return {
            "keycloak_url": self.base,
            "organization": org.get("alias") or self.options.name,
            "organization_id": org.get("id"),
            "realm": self.state.get("realm", self.options.realm),
            "shared_realm": self.options.shared_realm,
            "idp_alias": self.state.get("alias", self.options.alias),
            "actions": self.actions,
            "retained": self.retained,
        }


def find_organization(kc: Keycloak, shared: str, name: str) -> dict[str, Any] | None:
    return one(
        [
            o
            for o in kc.all(realm_path(shared) + "/organizations?briefRepresentation=false")
            if name in (o.get("id"), o.get("alias"), o.get("name"))
        ],
        "organization name, alias or ID",
    )


def receipt(org: dict[str, Any], shared: str) -> dict[str, Any] | None:
    raw = org.get("attributes", {}).get(RECEIPT)
    if raw is None:
        return None
    try:
        value = json.loads(raw[0]) if isinstance(raw, list) and len(raw) == 1 else None
        if (
            not isinstance(value, dict)
            or value["version"] != 1
            or value["shared_realm"] != shared
            or value["organization_id"] not in (org["id"], "pending")
            or not isinstance(value["owner"], str)
            or org.get("attributes", {}).get(OWNER) != [value["owner"]]
            or not isinstance(value["alias"], str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value["alias"])
            or not (value["realm"] is None or isinstance(value["realm"], str))
            or any(
                type(value[key]) is not bool
                for key in (
                    "created_organization",
                    "created_broker",
                    "created_provider",
                    "created_link",
                )
            )
        ):
            raise ValueError()
        return value
    except (ValueError, KeyError, TypeError):
        raise KeycloakError("Invalid organization ownership inventory; no changes made.") from None


def save_receipt(kc: Keycloak, shared: str, org: dict[str, Any], value: dict[str, Any]) -> None:
    current = kc.api(realm_path(shared) + "/organizations/" + enc(org["id"]))
    kc.api(
        realm_path(shared) + "/organizations/" + enc(org["id"]),
        "PUT",
        {
            **current,
            "attributes": {
                **current.get("attributes", {}),
                OWNER: [value["owner"]],
                RECEIPT: [encoded(value)],
            },
        },
    )


def plan_organization(kc: Keycloak, options: OrganizationOptions) -> OrganizationPlan:
    options.validate()
    root = realm_path(options.shared_realm)
    if options.realm:
        # The connection planner verifies shared contracts but never creates the realm here.
        if kc.api(realm_path(options.realm), optional=True) is None:
            raise KeycloakError("Company realm does not exist; create it separately first.")
        connection = plan_connection(kc, options.connection())
        state = connection.state
        actions = list(connection.actions)
    else:
        claim, redirects = shared_contract(kc, options.connection())
        if claim != FLAT_ORG_CLAIM:
            raise KeycloakError("Existing IdP onboarding requires the flat organization contract.")
        provider_path = root + "/identity-provider/instances/" + enc(options.alias)
        provider = kc.api(provider_path, optional=True)
        if (
            not provider
            or provider.get("providerId") != "oidc"
            or not provider.get("enabled", True)
        ):
            raise KeycloakError(
                "Select an existing enabled OIDC IdP; LDAP federation uses --realm."
            )
        cfg = provider.get("config", {})
        if (
            cfg.get("syncMode") != "FORCE"
            or provider.get("hideOnLoginPage", False)
            or (
                options.trust_email is not None
                and provider.get("trustEmail", False) != options.trust_email
            )
        ):
            raise KeycloakError(
                "Existing IdP needs visible login and FORCE sync; review its settings."
            )
        organizations = kc.all(root + "/organizations?briefRepresentation=false")
        org = one(
            [o for o in organizations if o.get("alias") == options.name], "organization alias"
        )
        if org and not org.get("enabled", True):
            raise KeycloakError("Existing organization is disabled.")
        linked = []
        for candidate in organizations:
            links = kc.api(root + "/organizations/" + enc(candidate["id"]) + "/identity-providers")
            if candidate == org:
                linked = links
                if any(p["alias"] != options.alias for p in links):
                    raise KeycloakError("Organization is already connected to another IdP.")
            elif any(p["alias"] == options.alias for p in links):
                raise KeycloakError("IdP is already connected to another organization.")
            if options.domain:
                domains = {d["name"].lower() for d in candidate.get("domains", [])}
                if (
                    candidate == org
                    and options.domain.lower() not in domains
                    or candidate != org
                    and options.domain.lower() in domains
                ):
                    raise KeycloakError(
                        "Organization domain conflicts with existing configuration."
                    )
        _, desired = mapper_specs(claim, options.alias, org)
        existing = kc.api(provider_path + "/mappers")
        missing = [m for m in desired if check_mapper(existing, m, importer=True)]
        actions = [] if org else ["Create organization " + options.name]
        if not any(p["alias"] == options.alias for p in linked):
            actions.append("Link existing company IdP to organization")
        actions += ["Add company IdP importer " + m["name"] for m in missing]
        state = {
            "organization": org,
            "provider": provider,
            "linked": linked,
            "claim_name": claim,
            "portal_redirects": redirects,
            "missing_importers": missing,
            "broker": None,
        }
    org = state["organization"]
    existing_receipt = receipt(org, options.shared_realm) if org else None
    association = one(
        [p for p in state["linked"] if p["alias"] == options.alias], "organization IdP link"
    )
    owns_link = bool(existing_receipt and existing_receipt["created_link"])
    membership_ready = association and any(
        entry.get("autoMembership") is True
        and entry.get("membershipType") == "UNMANAGED"
        and entry.get("organizationId", (org or {}).get("id")) == (org or {}).get("id")
        for entry in association.get("organizationLinks", [])
    )
    if association is None or (owns_link and not membership_ready):
        actions.append("Configure automatic unmanaged organization membership")
    if existing_receipt and existing_receipt["organization_id"] == "pending":
        actions.append("Finalize organization ownership inventory")
    if existing_receipt and (
        existing_receipt["realm"] != options.realm or existing_receipt["alias"] != options.alias
    ):
        raise KeycloakError("Organization inventory belongs to another identity connection.")
    if existing_receipt and not existing_receipt.get("cleaned"):
        for key, resource, marker in (
            ("created_broker", state.get("broker"), "attributes"),
            ("created_provider", state.get("provider"), "config"),
        ):
            if (
                existing_receipt[key]
                and resource
                and resource.get(marker, {}).get(OWNER) != existing_receipt["owner"]
            ):
                raise KeycloakError("Organization connection ownership changed; no changes made.")
    if actions and org and not existing_receipt and org.get("attributes", {}).get(OWNER):
        raise KeycloakError(
            "Existing organization has another ownership record; review it separately."
        )
    return OrganizationPlan(
        options, kc.base, actions, {**state, "receipt": existing_receipt, "alias": options.alias}
    )


def apply_organization(kc: Keycloak, options: OrganizationOptions) -> dict[str, Any]:
    plan = plan_organization(kc, options)
    if not plan.actions:
        return {"status": "configured", **plan.summary()}
    state, root = plan.state, realm_path(options.shared_realm)
    org = state["organization"]
    owned = state["receipt"]
    if owned is None or owned.get("cleaned"):
        owned = {
            "version": 1,
            "owner": "organization:" + uuid.uuid4().hex,
            "shared_realm": options.shared_realm,
            "realm": options.realm,
            "alias": options.alias,
            "created_organization": org is None,
            "created_provider": state["provider"] is None,
            "created_broker": bool(options.realm and state["broker"] is None),
            "created_link": not any(p["alias"] == options.alias for p in state["linked"]),
        }
    owner = owned["owner"]
    try:
        if org is None:
            # Persist the full receipt in the first write: retry can recover partial onboarding.
            body: dict[str, Any] = {
                "name": options.display_name or options.name,
                "alias": options.name,
                "enabled": True,
                "attributes": {OWNER: [owner]},
            }
            if options.domain:
                body["domains"] = [{"name": options.domain.lower(), "verified": False}]
            # Organization UUID is server-generated, so finalize its receipt immediately afterward.
            body["attributes"][RECEIPT] = [encoded({**owned, "organization_id": "pending"})]
            kc.api(root + "/organizations", "POST", body)
            org = find_organization(kc, options.shared_realm, options.name)
            if not org:
                raise KeycloakError("Organization was not found after creation.")
        owned["organization_id"] = org["id"]
        save_receipt(kc, options.shared_realm, org, owned)
        broker = state["broker"]
        if options.realm:
            company = realm_path(options.realm)
            if broker is None:
                kc.api(
                    company + "/clients",
                    "POST",
                    {
                        "clientId": "saas-broker",
                        "enabled": True,
                        "protocol": "openid-connect",
                        "publicClient": False,
                        "standardFlowEnabled": True,
                        "directAccessGrantsEnabled": False,
                        "serviceAccountsEnabled": False,
                        "implicitFlowEnabled": False,
                        "authorizationServicesEnabled": False,
                        "redirectUris": [state["callback"]],
                        "attributes": {OWNER: owner},
                    },
                )
                broker = one(kc.api(company + "/clients?clientId=saas-broker"), "broker client")
            if not broker:
                raise KeycloakError("Broker client missing after creation.")
            client = company + "/clients/" + enc(broker["id"])
            for name in state["missing_roles"]:
                kc.api(
                    client + "/roles",
                    "POST",
                    {"name": name, "composite": False, "attributes": {OWNER: [owner]}},
                )
            if state["profile_changes"]:
                profile = kc.api(company + "/users/profile")
                updated = profile_update(profile, state["claim_name"])
                if updated:
                    existing_names = {a["name"] for a in profile.get("attributes", [])}
                    for attr in updated["attributes"]:
                        if attr["name"] not in existing_names:
                            attr.setdefault("annotations", {})[OWNER] = owner
                    kc.api(company + "/users/profile", "PUT", updated)
            for mapper in state["missing_upstream"]:
                kc.api(
                    client + "/protocol-mappers/models",
                    "POST",
                    {**mapper, "config": {**mapper["config"], OWNER: owner}},
                )
        provider_path = root + "/identity-provider/instances/" + enc(options.alias)
        if state["provider"] is None:
            assert broker is not None and options.realm is not None
            secret = kc.api(
                realm_path(options.realm) + "/clients/" + enc(broker["id"]) + "/client-secret"
            ).get("value")
            if not secret:
                raise KeycloakError("Broker client has no generated secret.")
            issuer = state["issuer"]
            kc.api(
                root + "/identity-provider/instances",
                "POST",
                {
                    "alias": options.alias,
                    "displayName": options.display_name or options.name,
                    "providerId": "oidc",
                    "enabled": True,
                    "trustEmail": bool(options.trust_email),
                    "hideOnLoginPage": False,
                    "config": {
                        OWNER: owner,
                        "issuer": issuer,
                        "clientId": "saas-broker",
                        "clientSecret": secret,
                        "authorizationUrl": issuer + "/protocol/openid-connect/auth",
                        "tokenUrl": issuer + "/protocol/openid-connect/token",
                        "userInfoUrl": issuer + "/protocol/openid-connect/userinfo",
                        "logoutUrl": issuer + "/protocol/openid-connect/logout",
                        "jwksUrl": issuer + "/protocol/openid-connect/certs",
                        "useJwksUrl": "true",
                        "validateSignature": "true",
                        "clientAuthMethod": "client_secret_post",
                        "defaultScope": "openid email profile",
                        "syncMode": "FORCE",
                    },
                },
            )
        if not any(p["alias"] == options.alias for p in state["linked"]):
            kc.api(
                root + "/organizations/" + enc(org["id"]) + "/identity-providers",
                "POST",
                options.alias,
            )
        if owned["created_link"]:
            kc.api(
                root
                + "/organizations/"
                + enc(org["id"])
                + "/identity-providers/"
                + enc(options.alias),
                "PUT",
                {"autoMembership": True, "membershipType": "UNMANAGED"},
            )
        _, importers = mapper_specs(state["claim_name"], options.alias, org)
        existing = kc.api(provider_path + "/mappers")
        for mapper in importers:
            if check_mapper(existing, mapper, importer=True):
                kc.api(
                    provider_path + "/mappers",
                    "POST",
                    {**mapper, "config": {**mapper["config"], OWNER: owner}},
                )
        verified = plan_organization(kc, options)
        if verified.actions:
            raise KeycloakError("Organization configuration did not converge.")
        if not verified.state["receipt"] or verified.state["receipt"]["owner"] != owner:
            raise KeycloakError("Organization ownership did not persist; inspect before retrying.")
        return {"status": "configured", **verified.summary()}
    except KeycloakError as error:
        raise KeycloakError(
            f"{error} Onboarding may be partial; preview again before retrying."
        ) from None


def plan_organization_removal(
    kc: Keycloak,
    provider: Provider,
    options: OrganizationOptions,
    *,
    allow_unmanaged: bool = False,
) -> OrganizationPlan:
    options.validate(removing=True)
    org = find_organization(kc, options.shared_realm, options.name)
    plan = OrganizationPlan(options, kc.base, [], {"organization": org})
    if org is None:
        return plan
    if {str(org.get(key, "")).lower() for key in ("alias", "name")} & PROTECTED:
        raise KeycloakError("System/shared and seeded organizations are protected from removal.")
    root = realm_path(options.shared_realm)
    path = root + "/organizations/" + enc(org["id"])
    if kc.all(path + "/members"):
        raise KeycloakError("Organization has members; remove their memberships before cleanup.")
    subscriptions = provider.items("Subscriptions")
    if any(
        not isinstance(s.get("id"), str)
        or not isinstance(s.get("spec"), dict)
        or not isinstance(s["spec"].get("organization"), dict)
        or not isinstance(s["spec"]["organization"].get("id"), str)
        or not s["spec"]["organization"]["id"]
        for s in subscriptions
    ):
        raise KeycloakError(
            "Invalid subscription inventory; cannot establish organization dependencies."
        )
    dependencies = [s["id"] for s in subscriptions if s["spec"]["organization"]["id"] == org["id"]]
    if dependencies:
        raise KeycloakError(
            "Organization has subscriptions; remove them first: " + ", ".join(dependencies)
        )
    owned = receipt(org, options.shared_realm)
    legacy = False
    if owned is None and org.get("attributes", {}).get(OWNER):
        owned = legacy_receipt(kc, org, options.shared_realm)
        legacy = True
    if owned is None and not allow_unmanaged:
        raise KeycloakError(
            "Organization has no utility ownership inventory; review --allow-unmanaged."
        )
    links = kc.api(path + "/identity-providers")
    if owned and any(p["alias"] != owned["alias"] for p in links):
        raise KeycloakError("Organization has another IdP link; review it before removal.")
    if owned and options.realm and owned["realm"] != options.realm:
        raise KeycloakError("Selected realm differs from organization ownership inventory.")
    owner = owned["owner"] if owned else None
    alias = owned["alias"] if owned else None
    plan.state["alias"] = alias
    plan.state["realm"] = owned["realm"] if owned else options.realm
    plan.retained.append("Company realm, users/groups, LDAP federation and shared realm")
    operations = plan.operations
    if legacy:
        assert owned is not None
        operations.append(
            (
                "PUT",
                path,
                {**org, "attributes": {**org.get("attributes", {}), RECEIPT: [encoded(owned)]}},
                "Record legacy organization cleanup inventory",
            )
        )
    # Delete the organization last so its receipt survives interrupted cleanup.
    if not owned or owned["created_link"] or owned["created_organization"]:
        for link in links:
            operations.append(
                (
                    "DELETE",
                    path + "/identity-providers/" + enc(link["alias"]),
                    None,
                    "Unlink organization IdP " + link["alias"],
                )
            )
    if owned:
        assert isinstance(alias, str)
        idp_path = root + "/identity-provider/instances/" + enc(alias)
        idp = kc.api(idp_path, optional=True)
        all_orgs = kc.all(root + "/organizations?briefRepresentation=false")
        if idp and owned["created_provider"]:
            if idp.get("config", {}).get(OWNER) != owner:
                raise KeycloakError("Organization IdP ownership changed; removal blocked.")
            for other in all_orgs:
                if other["id"] != org["id"] and any(
                    p["alias"] == alias
                    for p in kc.api(
                        root + "/organizations/" + enc(other["id"]) + "/identity-providers"
                    )
                ):
                    raise KeycloakError("Another organization uses the owned IdP; removal blocked.")
            operations.append(
                ("DELETE", idp_path, None, "Delete owned company IdP and its mappers")
            )
        elif idp:
            plan.retained.append("Pre-existing identity provider " + str(alias))
            for mapper in kc.api(idp_path + "/mappers"):
                if mapper.get("config", {}).get(OWNER) == owner:
                    operations.append(
                        (
                            "DELETE",
                            idp_path + "/mappers/" + enc(mapper["id"]),
                            None,
                            "Delete added IdP mapper " + mapper["name"],
                        )
                    )
        if owned["realm"]:
            company = realm_path(owned["realm"])
            if owned["realm"] in PROTECTED or owned["realm"] == options.shared_realm:
                raise KeycloakError("Organization inventory references a protected realm.")
            brokers = kc.api(company + "/clients?clientId=saas-broker", optional=True) or []
            for broker in brokers:
                client = company + "/clients/" + enc(broker["id"])
                roles = kc.all(client + "/roles?briefRepresentation=false")
                for role in roles:
                    if owned["created_broker"] or role.get("attributes", {}).get(OWNER) == [owner]:
                        role_path = client + "/roles/" + enc(role["name"])
                        if kc.all(role_path + "/users") or kc.all(role_path + "/groups"):
                            raise KeycloakError(
                                "Broker roles still have assignments; remove them before cleanup."
                            )
                if owned["created_broker"]:
                    if broker.get("attributes", {}).get(OWNER) != owner:
                        raise KeycloakError("Broker client ownership changed; removal blocked.")
                    issuer = kc.base + "/realms/" + enc(owned["realm"])
                    if any(
                        p["alias"] != alias
                        and p.get("config", {}).get("issuer") == issuer
                        and p.get("config", {}).get("clientId") == "saas-broker"
                        for p in kc.api(root + "/identity-provider/instances")
                    ):
                        raise KeycloakError("Another identity provider uses the broker client.")
                    operations.append(("DELETE", client, None, "Delete added broker client"))
                else:
                    for role in roles:
                        if role.get("attributes", {}).get(OWNER) == [owner]:
                            operations.append(
                                (
                                    "DELETE",
                                    client + "/roles/" + enc(role["name"]),
                                    None,
                                    "Delete added broker role " + role["name"],
                                )
                            )
                    for mapper in kc.api(client + "/protocol-mappers/models"):
                        if mapper.get("config", {}).get(OWNER) == owner:
                            operations.append(
                                (
                                    "DELETE",
                                    client + "/protocol-mappers/models/" + enc(mapper["id"]),
                                    None,
                                    "Delete added company mapper " + mapper["name"],
                                )
                            )
            profile = kc.api(company + "/users/profile", optional=True)
            if profile:
                updated = copy.deepcopy(profile)
                updated["attributes"] = [
                    a
                    for a in profile.get("attributes", [])
                    if a.get("annotations", {}).get(OWNER) != owner
                ]
                if updated != profile:
                    operations.append(
                        (
                            "PUT",
                            company + "/users/profile",
                            updated,
                            "Remove added company profile attributes",
                        )
                    )
    if not owned or owned["created_organization"]:
        operations.append(
            ("DELETE", path, None, "Delete organization " + org.get("alias", org["id"]))
        )
    elif operations or not owned.get("cleaned"):
        plan.retained.append("Pre-existing organization and its ownership receipt")
        operations.append(
            (
                "PUT",
                path,
                {
                    **org,
                    "attributes": {
                        **org.get("attributes", {}),
                        RECEIPT: [encoded({**owned, "cleaned": True})],
                    },
                },
                "Record completed organization cleanup",
            )
        )
    plan.actions = [description for _, _, _, description in operations]
    return plan


def legacy_receipt(kc: Keycloak, org: dict[str, Any], shared: str) -> dict[str, Any]:
    """Recover the earlier combined utility's exact owner, without adopting unrelated objects."""
    marks = org.get("attributes", {}).get(OWNER)
    if not isinstance(marks, list) or len(marks) != 1 or not isinstance(marks[0], str):
        raise KeycloakError("Organization has an unrecognized owner; cleanup is blocked.")
    owner = marks[0]
    source = owner.split(":", 1)[0]
    company = kc.api(realm_path(source), optional=True)
    old = inventory(company, source) if company else None
    if not old or old["owner"] != owner or old["shared_realm"] != shared:
        raise KeycloakError(
            "Organization ownership cannot be verified against its earlier realm inventory."
        )
    aliases = {
        p["alias"]
        for p in kc.api(
            realm_path(shared) + "/organizations/" + enc(org["id"]) + "/identity-providers"
        )
    }
    aliases |= {
        link["idp_alias"] for link in old.get("links", []) if link["organization_id"] == org["id"]
    }
    if len(aliases) != 1:
        raise KeycloakError("Earlier organization connection is ambiguous; cleanup is blocked.")
    alias = aliases.pop()
    idp = kc.api(realm_path(shared) + "/identity-provider/instances/" + enc(alias), optional=True)
    if idp and idp.get("config", {}).get("issuer") != kc.base + "/realms/" + enc(source):
        raise KeycloakError("Earlier IdP now points at a different realm; cleanup is blocked.")
    broker = one(kc.api(realm_path(source) + "/clients?clientId=saas-broker"), "broker client")
    return {
        "version": 1,
        "owner": owner,
        "organization_id": org["id"],
        "realm": source,
        "shared_realm": shared,
        "alias": alias,
        "created_organization": True,
        "created_link": True,
        "created_provider": bool(idp and idp.get("config", {}).get(OWNER) == owner),
        "created_broker": bool(broker and broker.get("attributes", {}).get(OWNER) == owner),
    }


def remove_organization(
    kc: Keycloak,
    provider: Provider,
    options: OrganizationOptions,
    *,
    allow_unmanaged: bool = False,
) -> dict[str, Any]:
    plan = plan_organization_removal(kc, provider, options, allow_unmanaged=allow_unmanaged)
    completed = []
    for method, path, payload, description in plan.operations:
        kc.api(path, method, payload, optional=method == "DELETE")
        if method == "DELETE":
            if "/identity-providers/" in path:
                collection, alias = path.rsplit("/", 1)
                remains = any(p["alias"] == alias for p in kc.api(collection))
            else:
                remains = kc.api(path, optional=True) is not None
            if remains:
                raise KeycloakError("Deleted organization resource remains; retry cleanup.")
        completed.append(description)
    verified = plan_organization_removal(kc, provider, options, allow_unmanaged=allow_unmanaged)
    if verified.actions:
        raise KeycloakError("Organization cleanup did not converge; preview before retrying.")
    return {"status": "removed", **plan.summary(), "actions": [], "completed_actions": completed}
