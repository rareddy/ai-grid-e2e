"""Company directory setup, the CPA hub broker Secret and the organization IdP config file."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ai_grid_e2e.broker_secrets import (
    BrokerSecret,
    SecretOwner,
    SecretPlan,
    default_secret_name,
    ensure_secret,
    plan_secret_create,
    plan_secret_removal,
    remove_secret,
)
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.identity_providers import oidc_identity_provider, realm_issuer
from ai_grid_e2e.keycloak.groups import GroupOptions, apply_group, plan_group
from ai_grid_e2e.keycloak.realm import (
    RealmOptions,
    RealmPlan,
    apply_realm,
    broker_mappers,
    check_mapper,
    effective_mappers,
    one,
    plan_realm,
    realm_path,
)
from ai_grid_e2e.keycloak.removal import RemovalPlan, plan_removal, remove_realm
from ai_grid_e2e.keycloak.roles import (
    BROKER_ROLES,
    client_roles,
    role_group,
    verify_role_scope,
)
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.private_files import read_private, write_private

# Keycloak client attribute behind "Valid post logout redirect URIs".
POST_LOGOUT_ATTRIBUTE = "post.logout.redirect.uris"
POST_LOGOUT_SEPARATOR = "##"


def post_logout_uris(client: dict[str, Any]) -> list[str]:
    value = (client.get("attributes") or {}).get(POST_LOGOUT_ATTRIBUTE) or ""
    return [uri for uri in value.split(POST_LOGOUT_SEPARATOR) if uri]


@dataclass
class BrokerPlan:
    callback: str
    client: dict[str, Any] | None = field(repr=False)
    roles: list[str]
    mappers: list[dict[str, Any]] = field(repr=False)
    # A new client gets the redirect at creation; the preview still lists it.
    logout_missing: bool = True

    @property
    def logout_callback(self) -> str:
        """Where the company realm returns the browser after the shared broker's logout."""
        return self.callback + "/logout_response"

    @property
    def actions(self) -> list[str]:
        return (
            ([] if self.client else ["Create company saas-broker client"])
            + (
                ["Allow saas-broker post-logout redirect " + self.logout_callback]
                if self.logout_missing
                else []
            )
            + ["Create saas-broker role " + name for name in self.roles]
            + ["Add broker mapper for " + mapper["config"]["claim.name"] for mapper in self.mappers]
        )


def plan_broker(kc: Keycloak, options: RealmOptions, realm: dict[str, Any] | None) -> BrokerPlan:
    callback = (
        kc.base
        + "/realms/"
        + enc(options.shared_realm)
        + "/broker/"
        + enc(options.name)
        + "/endpoint"
    )
    mappers = broker_mappers()
    if realm is None:
        return BrokerPlan(callback, None, list(BROKER_ROLES), mappers)
    root = realm_path(options.name)
    client = one(kc.api(root + "/clients?clientId=saas-broker"), "company saas-broker client")
    if client is None:
        return BrokerPlan(callback, None, list(BROKER_ROLES), mappers)
    expected = {
        "enabled": True,
        "protocol": "openid-connect",
        "publicClient": False,
        "bearerOnly": False,
        "standardFlowEnabled": True,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": False,
        "clientAuthenticatorType": "client-secret",
    }
    if any(
        client.get(key) != value for key, value in expected.items()
    ) or callback not in client.get("redirectUris", []):
        raise AgError(
            "Existing saas-broker has incompatible settings/callback; it was not changed."
        )
    path = root + "/clients/" + enc(client["id"])
    scopes = kc.api(path + "/default-client-scopes")
    if not {"profile", "email"} <= {scope["name"] for scope in scopes}:
        raise AgError("Existing saas-broker needs profile and email as default client scopes.")
    verify_role_scope(kc, root, client)
    roles = client_roles(kc, root, client)
    existing = effective_mappers(kc, root, client)
    plan = BrokerPlan(
        callback,
        client,
        [r for r in BROKER_ROLES if r not in roles],
        [m for m in mappers if check_mapper(existing, m)],
    )
    plan.logout_missing = plan.logout_callback not in post_logout_uris(client)
    return plan


@dataclass(frozen=True)
class IdpFilePlan:
    """The organization IdP config file: CPA IdentityProvider JSON with no secret value."""

    path: Path
    document: dict[str, Any] = field(repr=False)
    action: str | None = None
    retained: str | None = None


def realm_idp_document(kc: Keycloak, realm: str, secret_name: str) -> dict[str, Any]:
    """What ``ag create organization REALM --idp-config-file`` accepts for this realm."""
    return oidc_identity_provider(realm_issuer(kc.base, realm), secret_name, title=realm)


def saved_document(path: Path) -> dict[str, Any] | None:
    if not path.exists() and not path.is_symlink():
        return None
    try:
        return read_private(path)
    except AgError:
        raise AgError(
            f"Organization IdP config {path} is not a private JSON file; it was not changed."
        ) from None


def plan_idp_file(path: Path, document: dict[str, Any], *, removing: bool) -> IdpFilePlan:
    path = path.expanduser().absolute()
    saved = saved_document(path)
    if removing:
        if saved is None:
            return IdpFilePlan(path, document)
        if saved != document:
            return IdpFilePlan(path, document, retained=f"{path}: changed since creation")
        return IdpFilePlan(path, document, f"Remove organization IdP config {path}")
    if saved is None:
        return IdpFilePlan(path, document, f"Write organization IdP config {path}")
    if saved != document:
        # The file is derived from the realm; a stale one (e.g. another environment's
        # Keycloak) is replaced. Non-private or non-JSON files are still refused above.
        return IdpFilePlan(path, document, f"Overwrite organization IdP config {path}")
    return IdpFilePlan(path, document)


# Directory groups every company realm starts with; tenant users and subscriptions
# pick from them. Groups admins/users also grant the saas-broker role of the same name.
DEFAULT_GROUPS = ("admins", "users")


def group_actions(kc: Keycloak, options: RealmOptions, groups: tuple[str, ...]) -> list[str]:
    """Plan only the missing groups; the realm may not exist yet."""
    exists = kc.api(realm_path(options.name), optional=True) is not None
    actions: list[str] = []
    for name in groups:
        group = GroupOptions(options.name, name, options.shared_realm)
        if exists:
            actions += plan_group(kc, group).actions
        else:
            group.validate()
            actions.append("Create group " + options.name + "/" + name)
            if role_group(name):
                actions.append(f"Grant saas-broker role {name} to group {options.name}/{name}")
    return actions


@dataclass
class CompanyPlan:
    remote: RealmPlan | RemovalPlan
    broker: BrokerPlan | None = field(default=None, repr=False)
    secret: SecretPlan | None = field(default=None, repr=False)
    idp: IdpFilePlan | None = None
    groups: tuple[str, ...] = ()
    group_actions: list[str] = field(default_factory=list)

    @property
    def actions(self) -> list[str]:
        broker = self.broker.actions if self.broker else []
        hub = [self.secret.action] if self.secret and self.secret.action else []
        idp = [self.idp.action] if self.idp and self.idp.action else []
        return self.remote.actions + broker + self.group_actions + hub + idp

    def summary(self) -> dict[str, Any]:
        remote = self.remote.summary()
        retained = list(remote.get("retained", []))
        for part in (self.secret, self.idp):
            if part and part.retained:
                retained.append(part.retained)
        return {
            **remote,
            "actions": self.actions,
            "broker_client": "saas-broker",
            **({"broker_redirect_uri": self.broker.callback} if self.broker else {}),
            **(
                {"broker_post_logout_redirect_uri": self.broker.logout_callback}
                if self.broker
                else {}
            ),
            **({"groups": list(self.groups)} if self.broker else {}),
            **(self.secret.summary() if self.secret else {}),
            **({"idp_config_file": str(self.idp.path)} if self.idp else {}),
            **({"retained": retained} if retained else {}),
        }


def secret_name_for(options_name: str, broker_secret: BrokerSecret | None) -> str:
    return broker_secret.name if broker_secret else default_secret_name(options_name)


def plan_company_realm(
    kc: Keycloak,
    options: RealmOptions,
    *,
    broker_secret: BrokerSecret | None = None,
    idp_file: Path | None = None,
    groups: tuple[str, ...] = DEFAULT_GROUPS,
) -> CompanyPlan:
    """Plan the realm, broker client and directory ``groups`` (default admins and users),
    plus the hub Secret and IdP file when given."""
    groups = tuple(dict.fromkeys(groups))
    remote = plan_realm(kc, options)
    realm = remote.state["realm"]
    broker = plan_broker(kc, options, realm)
    secret = (
        plan_secret_create(
            broker_secret, SecretOwner(kc.base, options.name, realm.get("id") if realm else None)
        )
        if broker_secret
        else None
    )
    document = realm_idp_document(kc, options.name, secret_name_for(options.name, broker_secret))
    idp = plan_idp_file(idp_file, document, removing=False) if idp_file else None
    return CompanyPlan(remote, broker, secret, idp, groups, group_actions(kc, options, groups))


def client_secret(kc: Keycloak, client_path: str) -> bytes:
    response = kc.api(client_path + "/client-secret")
    value = response.get("value") if isinstance(response, dict) else None
    if (
        not isinstance(value, str)
        or not value
        or len(value.encode()) > 65536
        or any(c.isspace() for c in value)
    ):
        raise AgError("Keycloak did not return a usable broker client secret.")
    return value.encode()


def apply_company_realm(
    kc: Keycloak,
    options: RealmOptions,
    *,
    broker_secret: BrokerSecret | None = None,
    idp_file: Path | None = None,
    groups: tuple[str, ...] = DEFAULT_GROUPS,
) -> dict[str, Any]:
    plan = plan_company_realm(
        kc, options, broker_secret=broker_secret, idp_file=idp_file, groups=groups
    )
    apply_realm(kc, options)
    realm = kc.api(realm_path(options.name))
    if not isinstance(realm.get("id"), str) or not realm["id"]:
        raise AgError("Keycloak realm readback lacks its server ID; inspect before retrying.")
    broker = plan_broker(kc, options, realm)
    root = realm_path(options.name)
    if broker.client is None:
        kc.api(
            root + "/clients",
            "POST",
            {
                "clientId": "saas-broker",
                "enabled": True,
                "protocol": "openid-connect",
                "publicClient": False,
                "bearerOnly": False,
                "clientAuthenticatorType": "client-secret",
                "standardFlowEnabled": True,
                "implicitFlowEnabled": False,
                "directAccessGrantsEnabled": False,
                "serviceAccountsEnabled": False,
                "fullScopeAllowed": True,
                "redirectUris": [broker.callback],
                "attributes": {POST_LOGOUT_ATTRIBUTE: broker.logout_callback},
                "defaultClientScopes": ["profile", "email"],
            },
        )
        broker = plan_broker(kc, options, realm)
    if broker.client is None:
        raise AgError("Broker client creation readback failed; inspect before retrying.")
    path = root + "/clients/" + enc(broker.client["id"])
    if broker.logout_missing:
        # Repair clients created before this setting; keep any other allowed logout URIs.
        uris = [*post_logout_uris(broker.client), broker.logout_callback]
        attributes = {
            **(broker.client.get("attributes") or {}),
            POST_LOGOUT_ATTRIBUTE: POST_LOGOUT_SEPARATOR.join(uris),
        }
        kc.api(path, "PUT", {**broker.client, "attributes": attributes})
    for role in broker.roles:
        kc.api(path + "/roles", "POST", {"name": role})
    for mapper in broker.mappers:
        kc.api(path + "/protocol-mappers/models", "POST", mapper)
    if plan_broker(kc, options, realm).actions:
        raise AgError("Broker configuration readback failed; inspect before retrying.")
    for name in plan.groups:
        apply_group(kc, GroupOptions(options.name, name, options.shared_realm))
    if broker_secret:
        ensure_secret(
            broker_secret,
            SecretOwner(kc.base, options.name, realm["id"]),
            client_secret(kc, path),
        )
    if plan.idp and plan.idp.action:
        # Re-check just before writing: skip an identical file, refuse a non-private one.
        current = plan_idp_file(plan.idp.path, plan.idp.document, removing=False)
        if current.action:
            write_private(current.path, current.document)
    return {
        "status": "configured",
        **plan.summary(),
        "actions": [],
        "completed_actions": plan.actions,
    }


def plan_company_removal(
    kc: Keycloak,
    name: str,
    shared_realm: str = "saas",
    *,
    allow_unmanaged: bool = False,
    broker_secret: BrokerSecret | None = None,
    idp_file: Path | None = None,
) -> CompanyPlan:
    remote = plan_removal(kc, name, shared_realm, allow_unmanaged=allow_unmanaged)
    realm = kc.api(realm_path(name), optional=True)
    secret = (
        plan_secret_removal(
            broker_secret, SecretOwner(kc.base, name, realm.get("id") if realm else None)
        )
        if broker_secret
        else None
    )
    document = realm_idp_document(kc, name, secret_name_for(name, broker_secret))
    idp = plan_idp_file(idp_file, document, removing=True) if idp_file else None
    return CompanyPlan(remote, None, secret, idp)


def remove_company_realm(
    kc: Keycloak,
    name: str,
    shared_realm: str = "saas",
    *,
    allow_unmanaged: bool = False,
    broker_secret: BrokerSecret | None = None,
    idp_file: Path | None = None,
) -> dict[str, Any]:
    plan = plan_company_removal(
        kc,
        name,
        shared_realm,
        allow_unmanaged=allow_unmanaged,
        broker_secret=broker_secret,
        idp_file=idp_file,
    )
    realm = kc.api(realm_path(name), optional=True)
    result = remove_realm(kc, name, shared_realm, allow_unmanaged=allow_unmanaged)
    if plan.secret:
        # The realm is gone; the Secret is checked against the reviewed realm ID.
        remove_secret(plan.secret, SecretOwner(kc.base, name, realm.get("id") if realm else None))
    if plan.idp and plan.idp.action:
        if saved_document(plan.idp.path) == plan.idp.document:
            try:
                plan.idp.path.unlink()
            except OSError:
                raise AgError(
                    "Realm removed; organization IdP config cleanup failed. Retry removal."
                ) from None
    summary = plan.summary()
    return {
        **result,
        **{key: summary[key] for key in ("broker_secret", "idp_config_file") if key in summary},
        "completed_actions": plan.actions,
    }
