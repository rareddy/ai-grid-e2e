# Create and remove a Keycloak realm

Realm lifecycle is separate from organization onboarding. `ag create realm` creates
an enabled company realm only. It does not create an organization, broker client or
shared IdP. Connect an existing realm with the [organization utility](organizations.md).
The former `--connect-to-grid` and organization/IdP flags are no longer accepted.

```bash
uv run ag create realm qe-company --interactive
uv run ag create realm qe-company --cluster ai-grid-hub --apply
uv run ag create organization qe-company --realm qe-company --context ai-grid-hub \
  --keycloak-url https://keycloak.example.test --client-secret-name qe-company-broker
```

The first command asks only for missing realm/placement details and offers to apply
a preview. Commands without `-i`/`--interactive` run without input collection.
Without `--apply`, creation and removal preview only. `--dry-run` prevents changes.
`--output json` emits a single preview/result object. `ai-grid` remains an alias for `ag`.
Organization onboarding requires a preconfigured broker client and CPA-readable
Secret; see [organization prerequisites](organizations.md). It uses CPA exclusively.

See [shared configuration](cli/configuration.md) for environment YAML, connection
options, credential references, TLS and interactive defaults.
Python callers can use [Keycloak environment resolution](automation.md#keycloak-environment-resolution)
for the same discovery and scoped protections without CLI arguments.

## Remove utility-created resources

```bash
uv run ag remove realm qe-company --cluster ai-grid-hub
uv run ag remove realm qe-company --cluster ai-grid-hub --apply --confirm-realm qe-company
```

Removal deletes only the selected realm and its contents. It never deletes shared
organizations or IdPs, including those created by the earlier combined command.
Remove the [organization connection](organizations.md) first. An IdP using the realm's
issuer or a pending organization inventory blocks realm deletion, even with
`--allow-unmanaged`. `saas`, `main`, `master`, the selected shared realm and seeded
company realms are protected.

The realm's `ai-grid-e2e.ownership` receipt establishes utility ownership. For a
manually created realm, preview `--allow-unmanaged` explicitly. This bypasses the
ownership requirement only; dependency and protected-realm guards still apply.
An older inventory that says a realm was reused also requires this explicit override
before the realm itself can be deleted.
Deleting a realm deletes all of its users, groups, clients and sessions, including
later additions. A reviewed deletion always requires exact realm-name confirmation:
use `--confirm-realm NAME` in CI, or type it at the terminal when prompted.

Python callers use `plan_realm`/`apply_realm` and `plan_removal`/`remove_realm` with
`RealmOptions`; current defaults manage the realm alone. Connected options are
rejected by realm creation. The older combined builders are isolated under `tests/support/` for historical
inventory regression coverage; current commands never select cascade cleanup.

Readback verifies stored realm configuration/deletion. It does not prove broker
login, model access or restart persistence. Existing runtime realms require the
platform's create-only import behavior; the utility reports startup-import risks
when deployment inspection is available. Follow the latest
[Keycloak Admin UI guide](../../ai-grid-work-notes/reference/keycloak-company-realm-admin-ui.md)
for the full end-user onboarding contract.
