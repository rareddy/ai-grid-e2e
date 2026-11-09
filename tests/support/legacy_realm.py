"""Historical setup simulator for MockTransport fixtures only; never shipped."""

from typing import Any

from ai_grid_e2e.errors import AgError as KeycloakError
from ai_grid_e2e.keycloak.ownership import INVENTORY, OWNER, encoded, inventory, new_inventory
from ai_grid_e2e.keycloak.realm import (
    FLAT_ORG_CLAIM,
    ORG_CLAIM,
    RealmOptions,
    RealmPlan,
    check_mapper,
    effective_mappers,
    mapper_specs,
    normalized,
    one,
    profile_update,
    realm_path,
    shared_contract,
)
from ai_grid_e2e.keycloak.roles import BROKER_ROLES, client_roles, verify_role_scope
from ai_grid_e2e.keycloak.transport import Keycloak, enc


def plan_connection(kc: Keycloak, options: RealmOptions) -> RealmPlan:
    options.validate()
    company = realm_path(options.name)
    realm = kc.api(company, optional=True)
    owned = inventory(realm, options.name) if realm else None
    if owned and owned["shared_realm"] != options.shared_realm:
        raise KeycloakError("This realm's utility inventory uses a different shared realm.")
    if realm and not realm.get("enabled", True):
        raise KeycloakError("Existing company realm is disabled; it was not modified.")
    actions = [] if realm else ["Create company realm " + options.name]
    plan = RealmPlan(options, kc.base, actions, {"realm": realm})
    if not options.connect_to_grid:
        return plan
    shared = realm_path(options.shared_realm)
    claim_name, redirects = shared_contract(kc, options)
    callback = (
        kc.base
        + "/realms/"
        + enc(options.shared_realm)
        + "/broker/"
        + enc(options.alias)
        + "/endpoint"
    )
    issuer = kc.base + "/realms/" + enc(options.name)
    broker = (
        one(kc.api(company + "/clients?clientId=saas-broker"), "company broker client")
        if realm
        else None
    )
    if broker and (
        broker.get("publicClient", True)
        or not broker.get("standardFlowEnabled")
        or not broker.get("enabled", True)
        or broker.get("protocol") != "openid-connect"
        or broker.get("directAccessGrantsEnabled", False)
        or broker.get("serviceAccountsEnabled", False)
        or broker.get("implicitFlowEnabled", False)
        or broker.get("authorizationServicesEnabled", False)
        or broker.get("redirectUris") != [callback]
    ):
        raise KeycloakError(
            "Existing saas-broker client is incompatible; no settings were overwritten."
        )
    if broker:
        scopes = kc.api(company + "/clients/" + enc(broker["id"]) + "/default-client-scopes")
        if not {"profile", "email"}.issubset({scope["name"] for scope in scopes}):
            raise KeycloakError(
                "Company broker requires profile and email as default client scopes; "
                "assign them before retrying."
            )
    organizations = kc.all(shared + "/organizations?briefRepresentation=false")
    organization = one(
        [o for o in organizations if o.get("alias") == options.organization], "organization alias"
    )
    if organization and not organization.get("enabled", True):
        raise KeycloakError("Existing organization is disabled.")
    if options.domain:
        for org in organizations:
            domains = {d["name"].lower() for d in org.get("domains", [])}
            if org == organization and options.domain.lower() not in domains:
                raise KeycloakError(
                    "Existing organization has different domains; review it separately."
                )
            if org != organization and options.domain.lower() in domains:
                raise KeycloakError("Another organization already owns the requested domain.")
    provider_path = shared + "/identity-provider/instances/" + enc(options.alias)
    provider = kc.api(provider_path, optional=True)
    if provider:
        cfg = provider.get("config", {})
        expected = {
            "issuer": issuer,
            "clientId": "saas-broker",
            "clientAuthMethod": "client_secret_post",
            "validateSignature": "true",
            "useJwksUrl": "true",
            "authorizationUrl": issuer + "/protocol/openid-connect/auth",
            "tokenUrl": issuer + "/protocol/openid-connect/token",
            "userInfoUrl": issuer + "/protocol/openid-connect/userinfo",
            "jwksUrl": issuer + "/protocol/openid-connect/certs",
        }
        if (
            not broker
            or provider.get("providerId") != "oidc"
            or not provider.get("enabled", True)
            or (
                options.trust_email is not None
                and provider.get("trustEmail", False) != options.trust_email
            )
            or (
                claim_name == FLAT_ORG_CLAIM
                and (
                    provider.get("hideOnLoginPage", False)
                    or cfg.get("syncMode") != "FORCE"
                    or not {"openid", "email", "profile"}.issubset(
                        set(cfg.get("defaultScope", "").split())
                    )
                )
            )
            or any(cfg.get(key) != value for key, value in expected.items())
        ):
            raise KeycloakError(
                "Existing IdP alias has an incompatible connection; no settings were overwritten."
            )
    linked = []
    for org in organizations:
        links = kc.api(shared + "/organizations/" + enc(org["id"]) + "/identity-providers")
        if org == organization:
            linked = links
            if links and not any(p["alias"] == options.alias for p in links):
                raise KeycloakError("Organization is already connected to another IdP.")
        elif any(p["alias"] == options.alias for p in links):
            raise KeycloakError("IdP alias is already connected to another organization.")
    upstream, importers = mapper_specs(claim_name, options.alias, organization, native=True)
    existing_upstream = effective_mappers(kc, company, broker) if broker else []
    existing_importers = kc.api(provider_path + "/mappers") if provider else []
    if claim_name != FLAT_ORG_CLAIM and any(
        m.get("config", {}).get("attribute") in ("maas_org_id", "maas_org_name")
        or m.get("config", {}).get("user.attribute") == "maas_roles"
        for m in existing_importers
    ):
        raise KeycloakError("Flat IdP bindings conflict with the legacy shared token contract.")
    if claim_name == FLAT_ORG_CLAIM and any(
        normalized(m.get("config", {}).get("claim.name")) in (ORG_CLAIM, "org_id", "org_name")
        for m in existing_upstream
    ):
        raise KeycloakError(
            "Upstream organization mappers conflict with broker-owned identity; migrate explicitly."
        )
    missing_upstream = [m for m in upstream if check_mapper(existing_upstream, m)]
    missing_importers = [m for m in importers if check_mapper(existing_importers, m, importer=True)]
    profile = kc.api(company + "/users/profile") if realm else None
    profile_changes = (
        None
        if claim_name == FLAT_ORG_CLAIM
        else (profile_update(profile, claim_name) if profile is not None else True)
    )
    missing_roles = []
    if claim_name == FLAT_ORG_CLAIM:
        roles = client_roles(kc, company, broker) if broker else {}
        if broker:
            verify_role_scope(kc, company, broker)
        if any(roles[name].get("composite", False) for name in BROKER_ROLES if name in roles):
            raise KeycloakError("Existing broker users/admins roles must not be composite.")
        missing_roles = [name for name in BROKER_ROLES if name not in roles]
    if not broker:
        actions.append("Create confidential saas-broker client with exact broker redirect")
    if not organization:
        actions.append("Create organization " + options.organization)
    if not provider:
        actions.append("Create company OIDC provider in " + options.shared_realm)
    if not any(p["alias"] == options.alias for p in linked):
        actions.append("Link company IdP to organization")
    if profile_changes:
        actions.append("Declare administrator-only MaaS attributes in company realm")
    actions += ["Create saas-broker client role " + name for name in missing_roles]
    actions += ["Add company mapper " + m["name"] for m in missing_upstream]
    actions += ["Add company IdP importer " + m["name"] for m in missing_importers]
    plan.state.update(
        {
            "claim_name": claim_name,
            "broker": broker,
            "organization": organization,
            "provider": provider,
            "linked": linked,
            "callback": callback,
            "issuer": issuer,
            "missing_upstream": missing_upstream,
            "missing_importers": missing_importers,
            "profile_changes": profile_changes,
            "missing_roles": missing_roles,
            "portal_redirects": redirects,
        }
    )
    return plan


def apply_legacy_realm(kc: Keycloak, options: RealmOptions) -> dict[str, Any]:
    """Earlier combined behavior retained for legacy inventory regression fixtures.

    Current commands and support callers use separate realm/organization operations.
    """
    plan = plan_connection(kc, options)
    state = plan.state
    company, shared = realm_path(options.name), realm_path(options.shared_realm)
    try:
        owned = inventory(state["realm"], options.name) if state["realm"] else None
        if plan.actions and not owned:
            owned = new_inventory(
                options.name, options.shared_realm, created=not bool(state["realm"])
            )
            if state["realm"]:
                kc.api(
                    company,
                    "PUT",
                    {
                        "attributes": {
                            **state["realm"].get("attributes", {}),
                            INVENTORY: encoded(owned),
                        }
                    },
                )
        owner = owned["owner"] if owned else None
        if not state["realm"]:
            assert owned is not None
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
        if options.connect_to_grid:
            if not state["broker"]:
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
            broker = one(kc.api(company + "/clients?clientId=saas-broker"), "created broker client")
            if not broker:
                raise KeycloakError("Broker client not found after creation.")
            for name in state["missing_roles"]:
                kc.api(
                    company + "/clients/" + enc(broker["id"]) + "/roles",
                    "POST",
                    {"name": name, "composite": False, "attributes": {OWNER: [owner]}},
                )
            if not state["organization"]:
                body: dict[str, Any] = {
                    "name": options.display_name or options.organization,
                    "alias": options.organization,
                    "enabled": True,
                    "attributes": {OWNER: [owner]},
                }
                if options.domain:
                    body["domains"] = [{"name": options.domain.lower(), "verified": False}]
                kc.api(shared + "/organizations", "POST", body)
            org = one(
                [
                    o
                    for o in kc.all(shared + "/organizations?briefRepresentation=false")
                    if o.get("alias") == options.organization
                ],
                "created organization",
            )
            if not org:
                raise KeycloakError("Organization not found after creation.")
            provider_path = shared + "/identity-provider/instances/" + enc(options.alias)
            if not state["provider"]:
                secret = kc.api(company + "/clients/" + enc(broker["id"]) + "/client-secret").get(
                    "value"
                )
                if not secret:
                    raise KeycloakError("The broker client has no generated secret.")
                issuer = state["issuer"]
                kc.api(
                    shared + "/identity-provider/instances",
                    "POST",
                    {
                        "alias": options.alias,
                        "displayName": options.display_name or options.organization,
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
                assert owned is not None
                link = {"organization_id": org["id"], "idp_alias": options.alias}
                if link not in owned.setdefault("links", []):
                    owned["links"].append(link)
                    current = kc.api(company)
                    kc.api(
                        company,
                        "PUT",
                        {
                            "attributes": {
                                **current.get("attributes", {}),
                                INVENTORY: encoded(owned),
                            }
                        },
                    )
                kc.api(
                    shared + "/organizations/" + enc(org["id"]) + "/identity-providers",
                    "POST",
                    options.alias,
                )
            if state["profile_changes"]:
                current_profile = kc.api(company + "/users/profile")
                updated = profile_update(current_profile, state["claim_name"])
                if updated:
                    existing_names = {a["name"] for a in current_profile.get("attributes", [])}
                    for attribute in updated["attributes"]:
                        if attribute["name"] not in existing_names:
                            attribute.setdefault("annotations", {})[OWNER] = owner
                    kc.api(company + "/users/profile", "PUT", updated)
            for mapper in state["missing_upstream"]:
                mapper["config"][OWNER] = owner
                kc.api(
                    company + "/clients/" + enc(broker["id"]) + "/protocol-mappers/models",
                    "POST",
                    mapper,
                )
            # Resolve broker-owned org bindings only after the actual organization UUID exists.
            _, desired_importers = mapper_specs(state["claim_name"], options.alias, org)
            existing_importers = kc.api(provider_path + "/mappers")
            for mapper in desired_importers:
                if not check_mapper(existing_importers, mapper, importer=True):
                    continue
                mapper["config"][OWNER] = owner
                kc.api(provider_path + "/mappers", "POST", mapper)
        verified = plan_connection(kc, options)
        if verified.actions:
            raise KeycloakError("Stored configuration did not converge to the requested setup.")
        return {"status": "configured", **verified.summary()}
    except KeycloakError as error:
        raise KeycloakError(
            f"{error} Creation may be partial. "
            "No rollback was attempted; preview again before retrying."
        ) from None


_original_plan = plan_connection
_original_apply = apply_legacy_realm


def plan_connection(kc, options):
    if not isinstance(kc.http._transport, __import__("httpx").MockTransport):
        raise RuntimeError("Historical fixture setup requires MockTransport")
    return _original_plan(kc, options)


def apply_legacy_realm(kc, options):
    if not isinstance(kc.http._transport, __import__("httpx").MockTransport):
        raise RuntimeError("Historical fixture setup requires MockTransport")
    return _original_apply(kc, options)
