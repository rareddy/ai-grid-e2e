# Create and remove a Keycloak realm

Keycloak is the framework’s maintained reference customer IdP. These utilities
manage that reference directory; production customers bring their own IdP. See
[the identity model](command-identities.md#customer-idp-and-keycloak-reference-implementation).

Realm lifecycle is separate from organization onboarding. `ag create realm` creates
an enabled company realm, prepares its confidential `saas-broker` client and exports
that client's secret to a private local file. It does not create an organization or
shared IdP. Connect the realm with the [organization utility](organizations.md).
The former `--connect-to-grid` and organization/IdP flags are no longer accepted.

```bash
uv run ag create realm acme-corp --interactive
uv run ag create realm acme-corp --secret-file .secrets/acme-corp-broker.secret --apply
oc --context=ai-grid-hub -n ai-grid-idp-secrets create secret generic acme-corp-broker \
  --from-file=client-secret=.secrets/acme-corp-broker.secret
uv run ag create organization acme-corp --realm acme-corp --context ai-grid-hub \
  --domain acme.corp --client-secret-name acme-corp-broker --apply
```

The first command asks only for missing realm/placement details and offers to apply
a preview. Commands without `-i`/`--interactive` run without input collection.
Without `--apply`, creation and removal preview only. `--dry-run` prevents changes.
`--output json` emits a single preview/result object. `ai-grid` remains an alias for `ag`.
The configured `keycloak.url` supplies the organization command's issuer base.
The `oc` command is a separate administrator setup step: the realm utility saves
the file but does not upload or delete Kubernetes Secrets. Verify CPA's backend
`AI_GRID_IDP_SECRET_NAMESPACE`; the current development deployment uses
`ai-grid-idp-secrets`. See [organization prerequisites](organizations.md).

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

The result prints `secret_file`, never the secret. `--secret-file PATH` selects the
initial export location. The default is
`.secrets/realms/TARGET_HASH/REALM_NAME-broker.secret`, scoped to Keycloak URL and
realm; `AG_SECRETS_DIR` changes its root. Files use mode `0600` in a private `0700`
directory, with exact bytes and no trailing newline. Keep them out of Git and CI
artifacts. Kubernetes `--from-file` sends those bytes without putting the credential
in command history or command arguments.

A private receipt under `.state/realms/` records the realm/client IDs, absolute
output path, file identity and checksum. `AG_STATE_DIR` changes this root;
`--state-dir` overrides the receipt directory. Preserve that state and use the same
directory for removal. A repeated create reuses the tracked location, even when
`--secret-file` is omitted. An untracked output file is never overwritten. A changed
or rotated secret is reported for explicit inspection, not silently replaced.
An interrupted empty file reservation or a missing owned export can be recovered
by re-running the same create command; Keycloak's client secret is retrieved again,
not regenerated. No automatic mutation retry or rollback is performed.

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
After confirmed realm absence it removes the unchanged tracked local broker-secret
file and its receipt. This also works if the realm was already deleted. Symlink,
replacement, content or permission changes refuse cleanup; `--allow-unmanaged`
does not bypass local file ownership. A failed remote deletion retains the file.
If local cleanup fails after deletion, the receipt remains for a repeated remove.
The separately uploaded Kubernetes Secret remains administrator-managed.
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
`secret_file`/`state_dir` paths. The lower-level `keycloak.realm` helpers remain
available for bare directory setup without a broker or local export. Connected
options are rejected by realm creation. The older combined builders are isolated under `tests/support/` for historical
inventory regression coverage; current commands never select cascade cleanup.

Readback verifies stored realm configuration/deletion. It does not prove broker
login, model access or restart persistence. Existing runtime realms require the
platform's create-only import behavior; the utility reports startup-import risks
when deployment inspection is available. Follow the latest
[Keycloak Admin UI guide](../../ai-grid-work-notes/reference/keycloak-company-realm-admin-ui.md)
for the full end-user onboarding contract.
