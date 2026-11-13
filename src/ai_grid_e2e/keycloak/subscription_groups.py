"""Opt-in read-only group discovery for the reference Keycloak IdP."""

import re
from typing import Any
from urllib.parse import unquote

from ai_grid_e2e.errors import AgError, HttpStatusError
from ai_grid_e2e.keycloak.inventory import require_realm
from ai_grid_e2e.keycloak.realm import FLAT_ORG_CLAIM, realm_path
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.keycloak.users import UserOptions, company_directory_groups, validate_broker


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
    claim_name = validate_broker(
        kc,
        UserOptions(selected, "qe-subscription-check", shared_realm=shared_realm),
        aliases_for_realm[0],
        kc.api(realm_path(selected) + "/users/profile"),
        org,
    )
    result["identity_contract"] = "flat" if claim_name == FLAT_ORG_CLAIM else "legacy"
    result["realm"] = selected
    result["groups"] = company_directory_groups(
        kc, selected, org["id"], native=claim_name == FLAT_ORG_CLAIM
    )
    return result
