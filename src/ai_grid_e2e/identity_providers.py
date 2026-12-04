"""CPA organization identity-provider (OIDC) validation, shared by create and patch.

Field names follow the provider API's ``IdentityProvider``/``OidcConfig`` messages
(ai-grid-provider-backend proto/ai_grid/v1/tenant_type.proto and
internal/servers/identity_provider.go at cd03b7f, unchanged by PR #86 7e848ea).
The API stores Secret references only, never secret values.
"""

import re
from copy import deepcopy
from typing import Any
from urllib.parse import quote, urlsplit

from ai_grid_e2e.errors import AgError

FIELDS = frozenset({"title", "description", "enabled", "config"})
CONFIG_FIELDS = frozenset(
    {
        "clientId",
        "clientSecretSecretName",
        "issuer",
        "authorizationUrl",
        "tokenUrl",
        "defaultScopes",
        "userInfoUrl",
        "jwksUrl",
        "logoutUrl",
        "validateSignature",
    }
)
REQUIRED_CONFIG = (
    "clientId",
    "clientSecretSecretName",
    "issuer",
    "authorizationUrl",
    "tokenUrl",
    "jwksUrl",
)
URL_FIELDS = ("issuer", "authorizationUrl", "tokenUrl", "jwksUrl", "userInfoUrl", "logoutUrl")
INVALID_FIELDS = "Invalid CPA IdP fields; provide Secret references, never secret values."


def check_keys(value: Any) -> None:
    """Refuse fields outside the API's IdP message, at both levels supplied."""
    if not isinstance(value, dict) or set(value) - FIELDS:
        raise AgError(INVALID_FIELDS)
    config = value.get("config")
    if config is not None and (not isinstance(config, dict) or set(config) - CONFIG_FIELDS):
        raise AgError(INVALID_FIELDS)


# CPA's clientSecretSecretName rule: a Kubernetes Secret (DNS subdomain) name, no namespace.
SECRET_NAME = re.compile(r"[a-z0-9]([-a-z0-9.]*[a-z0-9])?")


def valid_secret_name(name: str) -> bool:
    return len(name) <= 253 and bool(SECRET_NAME.fullmatch(name))


def validate(value: Any) -> None:
    """Check a complete IdP: required OIDC settings and HTTPS endpoints."""
    if not isinstance(value, dict) or not isinstance(value.get("config"), dict):
        raise AgError("CPA IdP config is required with: " + ", ".join(REQUIRED_CONFIG) + ".")
    config = value["config"]
    for field in ("title", "description"):
        if value.get(field) is not None and not isinstance(value[field], str):
            raise AgError(f"CPA IdP {field} must be a string.")
    if value.get("enabled") is not None and value["enabled"] is not True:
        raise AgError("CPA IdP enabled must be true.")
    if (
        config.get("validateSignature") is not None
        and type(config["validateSignature"]) is not bool
    ):
        raise AgError("CPA IdP validateSignature must be a boolean.")
    for field in (*REQUIRED_CONFIG, "defaultScopes", "userInfoUrl", "logoutUrl"):
        if config.get(field) is not None and not isinstance(config[field], str):
            raise AgError(f"CPA IdP {field} must be a string.")
    for field in REQUIRED_CONFIG:
        # CPA needs a JWKS URL only to validate signatures (validateSignature defaults on).
        if field == "jwksUrl" and config.get("validateSignature") is False:
            continue
        if not isinstance(config.get(field), str) or not config[field].strip():
            raise AgError(f"CPA IdP configuration requires {field}.")
    secret = config.get("clientSecretSecretName")
    if isinstance(secret, str) and secret.strip() and not valid_secret_name(secret.strip()):
        namespaced = " without a namespace prefix" if "/" in secret else ""
        raise AgError(
            f"CPA IdP clientSecretSecretName {secret.strip()!r} must be a Kubernetes Secret "
            f"name{namespaced} (lowercase letters, digits, '-' and '.'), for example REALM-broker."
        )
    for field in URL_FIELDS:
        if config.get(field):
            try:
                url = urlsplit(trim(config[field]))
                valid = bool(url.hostname)
            except ValueError:
                raise AgError("OIDC URLs must use valid HTTPS endpoints.") from None
            if (
                url.scheme != "https"
                or not valid
                or url.username
                or url.password
                or url.query
                or url.fragment
            ):
                raise AgError("OIDC URLs must use HTTPS without credentials, query or fragment.")


def trim(value: str) -> str:
    """Match CPA's Unicode whitespace and BOM trimming."""
    while value and (value[0].isspace() or value[0] == "\ufeff"):
        value = value[1:]
    while value and (value[-1].isspace() or value[-1] == "\ufeff"):
        value = value[:-1]
    return value


def normalize_write(
    value: dict[str, Any], title: str, supplied: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Normalize creation or explicitly patched fields without filling untouched fields."""
    result = deepcopy(value)
    fields = FIELDS if supplied is None else supplied.keys()
    config = result["config"]
    config_fields = CONFIG_FIELDS if supplied is None else supplied.get("config", {}).keys()
    if "title" in fields:
        result["title"] = trim(result.get("title") or "") or title
    if "enabled" in fields and result.get("enabled") is None:
        result["enabled"] = True
    for field in config_fields:
        if field in CONFIG_FIELDS and isinstance(config.get(field), str):
            config[field] = trim(config[field])
    if "defaultScopes" in config_fields:
        config["defaultScopes"] = config.get("defaultScopes") or "openid profile email"
    if "validateSignature" in config_fields and config.get("validateSignature") is None:
        config["validateSignature"] = True
    return result


def identity_provider(value: dict[str, Any], title: str) -> dict[str, Any]:
    """Validate a complete IdP for organization creation and add CPA's defaults."""
    check_keys(value)
    validate(value)
    return normalize_write(value, title)


def realm_issuer(keycloak_url: str, realm: str) -> str:
    return keycloak_url.rstrip("/") + "/realms/" + quote(realm, safe="")


def oidc_identity_provider(
    issuer: str,
    secret_name: str,
    *,
    client_id: str = "saas-broker",
    title: str | None = None,
) -> dict[str, Any]:
    """A CPA IdP for a Keycloak-style OIDC issuer and its broker Secret name."""
    root = issuer.rstrip("/") + "/protocol/openid-connect"
    config = {
        "clientId": client_id,
        "clientSecretSecretName": secret_name,
        "issuer": issuer,
        "authorizationUrl": root + "/auth",
        "tokenUrl": root + "/token",
        "userInfoUrl": root + "/userinfo",
        "jwksUrl": root + "/certs",
        "logoutUrl": root + "/logout",
    }
    return {"title": title, "config": config} if title is not None else {"config": config}
