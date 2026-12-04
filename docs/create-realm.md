# Create and remove a Keycloak realm

Keycloak is the framework’s maintained reference customer IdP. These utilities
manage that reference directory; production customers bring their own IdP. See
[the identity model](command-identities.md#customer-idp-and-keycloak-reference-implementation).

Realm lifecycle is separate from organization onboarding. `ag create realm` creates
an enabled company realm, prepares its confidential `saas-broker` client, writes
that client's secret to the CPA hub as the Kubernetes Secret CPA reads (the broker
Secret), and saves an organization IdP config file. It does not create an
organization or shared IdP. Connect the realm with the
[organization utility](organizations.md), passing that file. The former
`--connect-to-grid` and organization/IdP flags are no longer accepted.

```bash
uv run ag create realm acme-corp --interactive
uv run ag create realm acme-corp --apply
uv run ag create organization acme-corp --context ai-grid-hub \
  --idp-config-file .config/idp/acme-corp.json --domain acme.corp --apply
```

The first command asks only for missing realm/placement details and offers to apply
a preview. Commands without `-i`/`--interactive` run without input collection.
Without `--apply`, creation and removal preview only. `--dry-run` prevents changes.
`--output json` emits a single preview/result object
([output and exit codes](automation.md#output-and-exit-codes)). `ai-grid` remains an alias for `ag`.
The realm result reports its directory groups, the broker Secret's name, namespace,
key and hub context, and the organization IdP config file.

## Default directory groups

Realm creation also creates the directory groups `admins` and `users`, with the
utility's ownership marker. `ag create user -i` and
`ag create subscription -i --groups-from-keycloak` list the realm's groups, so both
offer them. Repeat `--group NAME` to create other groups instead of the defaults, or
pass `--no-groups` to create none; `ag create group` still adds more later. Existing
groups of the same name are reused unchanged. These are directory groups: a group
named `admins` doesn't grant the organization's `admins` role, which
`ag create user --role admins` assigns separately. Deleting the realm deletes its
groups.

## Organization IdP config file

Realm creation saves the CPA `IdentityProvider` JSON for the realm, ready for
`ag create organization REALM --idp-config-file FILE`: title (the realm name), the
`saas-broker` client ID, the broker Secret name, and the realm's issuer,
authorization, token, userinfo, JWKS and logout endpoints. It contains no secret
value. The issuer base is the Keycloak URL that realm creation used.

- **Location:** `--idp-file PATH`, default `idp/REALM.json` beside the environment
  file (`.config/idp/REALM.json` for the default `.config/ai-grid.yaml`). The file
  is written with mode `0600` in a private `0700` directory.
- **Repeats:** an identical existing file is kept. A private JSON file with other
  content (for example, one written for another environment's Keycloak) is
  overwritten; the preview lists `Overwrite organization IdP config`. A non-private
  or non-JSON file, or a symlink, is refused before any change.
- **Removal:** `ag remove realm` deletes the file after confirmed realm deletion if
  it is unchanged, and reports an edited file as retained. Use the same `--idp-file`.

The organization name must equal the realm name, because the broker callback uses
it as the company alias.

## CPA broker Secret

CPA reads an organization IdP's client secret from a Kubernetes Secret on the hub,
named by `clientSecretSecretName`, under key `client-secret`, in its IdP-secret
namespace. Realm creation writes that Secret; there is no separate upload step.

- **Name:** `--secret-name NAME`, default `REALM-broker` (for example
  `acme-corp-broker`). It must be a valid Kubernetes Secret name; choose one
  explicitly for a realm name that isn't.
- **Hub and namespace:** the CPA hub is `provider.context` (or the environment's
  only `hub` cluster). The namespace is `provider.idp-secret-namespace`, default
  `ai-grid-idp-secrets`, matching the backend's `AI_GRID_IDP_SECRET_NAMESPACE`
  default. Realm commands therefore need the environment file; `--url` alone can't
  reach the hub. They use the hub context's own login (cloud provider admin, permitted
  to create Secrets in that namespace), separately from the Keycloak credentials.
- **Transport:** the secret bytes go to `oc create -f -` on stdin; they never appear
  in command arguments, output or the audit log.
- **Ownership:** the Secret is labelled `app.kubernetes.io/managed-by: ai-grid-e2e`
  and annotated with the Keycloak URL, realm name and realm ID. A repeated create
  verifies that the existing owned Secret holds the realm's current client secret.
  A Secret with that name that this realm didn't create, or whose value differs, is
  refused without changes; choose another `--secret-name` or inspect it.
- **Removal:** `ag remove realm` deletes the Secret after confirmed realm deletion,
  only if it is still the same owned object. Any other Secret under that name is
  reported as retained. Use the same `--secret-name` used at creation.

## Broker setup and local secret

The client enables confidential OIDC standard flow and disables implicit flow,
direct password grants and service accounts. The callback is inferred as
`KEYCLOAK_URL/realms/SHARED_REALM/broker/REALM_NAME/endpoint`; use the same name for
the CPA organization. If a different company alias is needed, prepare its client
callback explicitly before onboarding. `profile` and `email` are default scopes.
The utility creates `users` and `admins` client roles and native group/client-role
mappers for `groups` and `roles` in ID tokens and userinfo. It does not create
directory groups, users, shared-realm importers or synthetic group choices.

Re-running `ag create realm` also prepares a realm created with the older utility.
It preserves a compatible existing client and its secret; incompatible client,
callback, scope or mapper settings are refused rather than overwritten. A reused
realm does not acquire realm-deletion ownership automatically.

Keycloak may omit the roles mapper's empty role prefix when saving it. The utility
accepts that as equivalent to an empty prefix; nonempty prefixes remain conflicts.

The client secret is read from Keycloak for the hub Secret and never saved locally
or printed. A repeated create reads it again (it is not regenerated) and verifies the
hub Secret. A rotated client secret is reported for inspection, not written over the
Secret. An interrupted create can be resumed by running the same command. No
automatic mutation retry or rollback is performed.

Earlier versions saved the client secret under `.secrets/realms/` with receipts
under `.state/realms/`. Those files are no longer used or cleaned up; delete them
once the matching hub Secret exists.

See [shared configuration](cli/configuration.md) for environment YAML, connection
options, credential references, TLS and interactive defaults.
Python callers can use [Keycloak environment resolution](automation.md#keycloak-environment-resolution)
for the same discovery and scoped protections without CLI arguments.

## Remove utility-created resources

```bash
uv run ag remove realm acme-corp --cluster ai-grid-hub
uv run ag remove realm acme-corp --cluster ai-grid-hub --apply --confirm-realm acme-corp
```

Removal deletes only the selected realm and its contents. It never deletes shared
organizations or IdPs, including those created by the earlier combined command.
Remove the [organization connection](organizations.md) first. An IdP using the realm's
issuer or a pending local organization receipt blocks realm deletion, even with
`--allow-unmanaged`. `saas`, `main`, `master`, the selected shared realm and seeded
company realms are protected.

The realm's `ai-grid-e2e.ownership` receipt establishes utility ownership. For a
manually created realm, preview `--allow-unmanaged` explicitly. This bypasses the
ownership requirement only; dependency and protected-realm guards still apply.
An older inventory that says a realm was reused also requires this explicit override
before the realm itself can be deleted.
After confirmed realm absence it removes the owned CPA broker Secret
([CPA broker Secret](#cpa-broker-secret)) and the unchanged organization IdP config
file. This also works if the realm was already deleted. `--allow-unmanaged` doesn't
bypass Secret or file ownership. A failed remote deletion keeps both; a repeated
remove finishes an interrupted cleanup.
Deleting a realm deletes all of its users, groups, clients and sessions, including
later additions. A reviewed deletion always requires exact realm-name confirmation:
use `--confirm-realm NAME` for automation, or opt into the typed prompt with `-i`.
Attaching a terminal alone does not enable prompts.

Realm removal checks reconciled shared-realm organization/IdP dependencies and local
receipts through Keycloak. It does not query CPA. A CPA organization whose IdP has not
reconciled yet may therefore be invisible to this guard; finish or remove pending
onboarding before realm removal. Keeping realm-only removal independent of CPA
credentials/availability is an accepted limitation.

Python callers use `keycloak.company.plan_company_realm`/`apply_company_realm` and
`plan_company_removal`/`remove_company_realm`, with `RealmOptions` and optional
`broker_secret` (from `broker_secrets.open_broker_secret`) and `idp_file`. The
lower-level `keycloak.realm` helpers remain available for bare directory setup
without a broker. Connected
options are rejected by realm creation. The older combined builders are isolated under `tests/support/` for historical
inventory regression coverage; current commands never select cascade cleanup.

Readback verifies stored realm configuration/deletion. It does not prove broker
login, model access or restart persistence. Existing runtime realms require the
platform's create-only import behavior; the utility reports startup-import risks
when deployment inspection is available. Follow the latest
[Keycloak Admin UI guide](../../ai-grid-work-notes/reference/keycloak-company-realm-admin-ui.md)
for the full end-user onboarding contract.
