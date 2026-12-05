"""Opt-in read-only group discovery for the reference Keycloak IdP."""

import re
from typing import Any
from urllib.parse import unquote

from ai_grid_e2e.errors import AgError, HttpStatusError
from ai_grid_e2e.keycloak.inventory import require_realm
from ai_grid_e2e.keycloak.realm import (
    ORGANIZATION_CLAIMS,
    broker_mappers,
    check_mapper,
    effective_mappers,
    importer_mappers,
    normalized,
    one,
    realm_path,
    verify_shared_profile,
)
from ai_grid_e2e.keycloak.roles import BROKER_ROLES, client_roles, verify_role_scope
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.keycloak.users import company_directory_groups


def validate_broker(
    kc: Keycloak, realm: str, shared_realm: str, alias: str, organization: dict[str, Any]
) -> None:
    """Verify the company realm's broker claims and the organization's shared importers."""
    company, shared = realm_path(realm), realm_path(shared_realm)
    provider_path = shared + "/identity-provider/instances/" + enc(alias)
    provider = kc.api(provider_path)
    if (
        provider.get("providerId") != "oidc"
        or not provider.get("enabled", True)
        or provider.get("config", {}).get("issuer") != kc.base + "/realms/" + enc(realm)
    ):
        raise AgError("The company OIDC provider must be enabled.")
    client_id = provider.get("config", {}).get("clientId")
    if not client_id:
        raise AgError("The company IdP has no broker client ID.")
    broker = one(kc.api(company + "/clients?clientId=" + enc(client_id)), "company broker client")
    if not broker or not broker.get("enabled", True) or broker.get("publicClient", True):
        raise AgError("The company broker client must exist, be enabled, and be confidential.")
    verify_shared_profile(kc, shared_realm)
    mappers = effective_mappers(kc, company, broker)
    if {normalized(m.get("config", {}).get("claim.name")) for m in mappers} & ORGANIZATION_CLAIMS:
        raise AgError(
            "Company broker must not transport organization identity upstream; "
            "review foreign mappers."
        )
    importers = kc.api(provider_path + "/mappers")
    if any(check_mapper(mappers, spec) for spec in broker_mappers()) or any(
        check_mapper(importers, spec, importer=True)
        for spec in importer_mappers(alias, organization)
    ):
        raise AgError("Company grant transport is incomplete; finish company realm setup first.")
    roles = client_roles(kc, company, broker)
    if any(name not in roles or roles[name].get("composite", False) for name in BROKER_ROLES):
        raise AgError("Company broker requires non-composite users and admins client roles.")
    verify_role_scope(kc, company, broker)


def discover_subscription_groups(
    kc: Keycloak,
    organization: dict[str, Any],
    shared_realm: str = "saas",
    *,
    realm: str | None = None,
) -> dict[str, Any]:
    """Read definitions only from this CPA organization's linked local realm."""
    result: dict[str, Any] = {"organization": organization}
    org = organization
    root = realm_path(shared_realm)
    try:
        links = kc.api(root + "/organizations/" + enc(org["id"]) + "/identity-providers")
        identities = kc.api(root + "/identity-provider/instances")
    except HttpStatusError as error:
        if error.status_code == 404:
            # A missing organization/endpoint is not necessarily a missing realm.
            require_realm(kc, shared_realm)
        raise
    aliases = {link["alias"] for link in links}
    candidates: set[str] = set()
    candidate_aliases: dict[str, list[str]] = {}
    prefix = kc.base + "/realms/"
    for identity in identities:
        issuer = identity.get("config", {}).get("issuer", "")
        if (
            identity.get("alias") not in aliases
            or identity.get("providerId") != "oidc"
            or not identity.get("enabled", True)
            or not issuer.startswith(prefix)
        ):
            continue
        source = unquote(issuer[len(prefix) :])
        if issuer != prefix + enc(source) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", source
        ):
            continue
        if source in (shared_realm, "saas", "master", "main"):
            continue
        if realm is None or source == realm:
            candidates.add(source)
            candidate_aliases.setdefault(source, []).append(identity["alias"])
    if len(candidates) != 1:
        if realm:
            require_realm(kc, realm)
        raise AgError(
            "Organization needs one linked local company realm; select a realm to disambiguate."
        )
    selected = candidates.pop()
    if not kc.api(realm_path(selected)).get("enabled", True):
        raise AgError("Organization's company realm is disabled.")
    aliases_for_realm = candidate_aliases[selected]
    if len(aliases_for_realm) != 1:
        raise AgError("Multiple company IdPs match; resolve the organization binding ambiguity.")
    validate_broker(kc, selected, shared_realm, aliases_for_realm[0], org)
    result["realm"] = selected
    result["groups"] = company_directory_groups(kc, selected)
    return result
