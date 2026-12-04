# Organizations through CPA

All organization operations use the cloud provider admin (CPA) `Tenants` API.
The utility never calls Keycloak directly to create, inspect or delete an
organization, IdP, broker client or mapper. The CPA backend owns its Keycloak work.
Realm lifecycle remains separate.

Customers bring their own IdP in production. Keycloak is the framework’s reference
customer IdP; creating a company realm is needed only when provisioning that
reference directory. To onboard an existing external OIDC IdP, use the supported
CPA `--idp-config-file` path below and retain the customer’s directory and accounts.

## Inventory

```bash
uv run ag list organizations --context ai-grid-hub
uv run ag get organization 'Grid Tenant 1' --context ai-grid-hub -o json
```

Use the CPA organization name or UUID. Ambiguous names are refused. Provider
credentials, URL/Route discovery and TLS settings follow
[provider inventory](provider-inventory.md). There is no tenant identity fallback.

## Create

Create an organization record without an IdP:

```bash
uv run ag create organization acme-corp --context ai-grid-hub --domain acme.corp
# Add --apply after reviewing the preview.
```

To connect a company realm, run [realm creation](create-realm.md). It prepares the
confidential broker client, native roles and claim mappers, and writes the client
secret to the CPA hub as the Kubernetes Secret CPA reads (key `client-secret`,
default name `REALM-broker`, in `provider.idp-secret-namespace`, default
`ai-grid-idp-secrets`). It also saves the organization IdP config file this command
accepts. The realm result reports both; there is no separate upload step
([CPA broker Secret](create-realm.md#cpa-broker-secret),
[IdP config file](create-realm.md#organization-idp-config-file)).

```bash
uv run ag create realm acme-corp --apply
uv run ag create organization acme-corp --context ai-grid-hub \
  --idp-config-file .config/idp/acme-corp.json --domain acme.corp
```

The organization name must equal the realm name. Alternatively, derive the same IdP
from the realm with `--realm`, `--keycloak-url` and `--client-secret-name`:

For a manually maintained customer directory, prepare equivalent settings using the
company-realm/client portions of the
[Keycloak guide](../../ai-grid-work-notes/reference/keycloak-company-realm-admin-ui.md),
and create the Kubernetes Secret yourself in the namespace CPA's backend
`AI_GRID_IDP_SECRET_NAMESPACE` selects; a Secret in the Keycloak namespace is not
sufficient. The broker client must allow the shared realm's broker callback for the
new organization name. The organization command doesn't create the Secret:
`--client-secret-name` only references it.

```bash
uv run ag create organization acme-corp --context ai-grid-hub \
  --realm acme-corp --keycloak-url https://keycloak.example.test \
  --client-secret-name acme-corp-broker --domain acme.corp
```

`--keycloak-url` can default from `keycloak.url` in the environment YAML. It is
used only to derive the issuer and standard Keycloak OIDC endpoint URLs. The
broker client ID defaults to `saas-broker`; override with `--broker-client-id`.
Alternatively, supply the complete Keycloak realm issuer with `--issuer`.
Realm/client existence and end-to-end login are not verified through direct
Keycloak access. CPA validates its inputs and resolves the Secret reference.
If creation returns HTTP 404, check the referenced Secret's namespace/key and the
IdP setup before treating it as a missing API route. Inspect CPA organization
inventory before retrying; a failed multi-step create may leave partial state.
The utility does not retry creation automatically.

For an external OIDC issuer, use `--idp-config-file FILE` containing the CPA
`IdentityProvider` JSON object:

```json
{
  "title": "acme-corp",
  "config": {
    "clientId": "company-broker",
    "clientSecretSecretName": "acme-corp-broker",
    "issuer": "https://idp.example.test",
    "authorizationUrl": "https://idp.example.test/authorize",
    "tokenUrl": "https://idp.example.test/token",
    "userInfoUrl": "https://idp.example.test/userinfo",
    "jwksUrl": "https://idp.example.test/jwks"
  }
}
```

```bash
uv run ag create organization acme-corp --context ai-grid-hub \
  --idp-config-file .config/company-idp.json --apply
```

Only Secret references are accepted, never secret values. `clientSecretSecretName` (and `--client-secret-name`) is the
Secret's own name, such as `acme-corp-broker`, without a namespace prefix; a
name that isn't a valid Kubernetes Secret name is refused before CPA is called. HTTPS is required for
OIDC endpoints. `jwksUrl` is required while `validateSignature` is true (the
default), matching CPA's validation. CPA requests `defaultScopes` (default
`openid profile email`) from the company IdP, so its broker client must allow the
`profile` and `email` scopes; `ag create realm` links both on `saas-broker`. With
`ai-grid-cluster-gitops` PR #294 and `ai-grid-provider-backend` PR #86, the IdP's
`preferred_username` is copied as an optional display label; the broker's `iss`
and `sub`, not a username or email, identify the platform user
([shared broker behavior](users.md#shared-broker-behavior-at-first-sign-in)).
CPA supplies the organization/IdP association and its claim
bindings; the utility does not reproduce them. Existing LDAP federation stays
in its company realm. The old `--idp-alias`, `--app-client`, `--trust-email` and
Keycloak administrator flags are no longer organization options: CPA controls
the supported IdP behavior. The API's create contract does not expose the old
reuse-an-existing-IdP workflow. Organization names follow CPA's lowercase DNS
name contract. At least one `--domain` is required (backend `3669f9b`): CPA finds a
user's organization, and so its identity provider, by email domain. Repeat `--domain`
for multiple domains. With `-i` and no `--domain`, the command asks for
comma-separated domains. A patch that removes an organization's last domain is
refused.

Creation previews by default. `-i` prompts for missing connection inputs and apply
confirmation; `--apply` executes and `--dry-run` prevents writes. Matching existing
records are reused without adopting ownership. Conflicting settings are refused;
use `ag patch organization` for supported updates, including adding or changing
an organization's IdP in place ([patch fields](resource-utilities.md)). Create/readback verifies the
UUID, name, domains and requested IdP configuration, not UI login or reconciliation.

## Remove

```bash
uv run ag remove organization acme-corp --context ai-grid-hub
uv run ag remove organization acme-corp --context ai-grid-hub --interactive
# CI: use the exact UUID printed in the preview:
uv run ag remove organization ORGANIZATION_UUID --context ai-grid-hub \
  --apply --confirm-organization ORGANIZATION_UUID
```

Deletion requires the local CPA creation receipt, an empty subscription
inventory, a valid CPA version and exact UUID confirmation. It pins the UUID and
version, rechecks dependencies and verifies absence afterward. `--allow-unmanaged`
permits a reviewed organization without a receipt; it does not bypass other guards.
Shared/system and seeded organizations are protected. No automatic mutation retry
or rollback is attempted.
Configured protections check both the resolved UUID and name, including when the
command selects an organization by its name.

Receipts are private non-secret files under gitignored `.state/organizations/`,
scoped to the provider endpoint and server-assigned UUID. Keep that state for
cleanup; `--state-dir` selects another private directory. Organizations created by
the older direct-Keycloak utility do not have these CPA receipts and require the
explicit unmanaged path. Legacy broker-client/mapping cleanup is not performed
by this command; its cleanup scope is CPA's `Tenants/Delete` contract.

`AG_STATE_DIR/organizations` selects a stable default receipt location across
working directories; `--state-dir` overrides it. Existing receipts are not moved.
Receipts use strict private regular-file reads and validated record shapes; symlinks
and corrupt inventories stop the operation. The [Python lifecycle helpers](automation.md#provider-lifecycle-and-patches-from-python)
share the CLI's operation lock, dependency checks, version pinning and readback.

CPA deletes the organization and any IdP it recorded as part of that organization.
It does not delete the company realm, upstream broker client, users/groups, LDAP
federation or externally prepared client Secret. Those remain prerequisites owned
outside this command.

Company directory membership belongs to the external IdP. Organization removal
neither lists nor deletes directory users/groups, and their presence does not
block removal. User/group operations likewise preserve the CPA organization.
The CLI and Python library keep these lifecycles separate; no member-list API is
required from CPA. Offline tests verify these request boundaries; this change
has not performed a live organization deletion.

Commands follow the existing [audit](audit.md) conventions. Replay preserves
configuration/Secret references and omits deletion confirmation; it never includes
credentials or raw IdP payloads. Catalog/API success does not establish a complete
company-login, subscription, API-key or inference scenario.
