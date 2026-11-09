# Create and remove subscriptions

`ag create subscription` starts from an **organization name or UUID**, resolves it
through the cloud provider admin (CPA) `Tenants/List` and `Tenants/Get` APIs, finds its
linked company realm, and offers that realm's defined groups. Model choices come
from the provider catalog. No group or model names are hardcoded.

The command uses the same provider API as the cloud provider console. The backend
writes the subscription and its managed `<name>-policy` access policy to Git; Argo CD
then delivers them. The utility does not write Kubernetes resources directly or
create/change users, groups, organizations, or model deployments.

**Approved Keycloak exception:** subscription creation retains read-only group
discovery. It uses the CPA-resolved organization UUID to read the IdP association,
select the linked company realm, validate its broker/group claim contract and list
group definitions. It does not list or resolve organizations through Keycloak and
does not write any directory resources. This lookup needs separate Keycloak read
permissions; the CPA credential is not reused as a directory credential.
Subscription removal uses CPA alone and does not connect to Keycloak.

Before creation, configure a limited directory reader: supply
`AI_GRID_DIRECTORY_READ_TOKEN`, a dedicated `--token-env` reference, or
`--client-id qe-directory-reader --auth-realm saas --client-secret-env QE_DIRECTORY_SECRET`.
The shared `AI_GRID_KEYCLOAK_TOKEN`, administrator password and bootstrap Secret are
not fallbacks for this read path. The account needs the GET permissions for shared
IdP/client/scope/mapper configuration and company groups; see
[directory authentication](cli/configuration.md#directory-discovery-and-credentials).

## Interactive use

```bash
uv run ag create subscription --organization acme-corp --cluster ai-grid-hub --interactive
```

If `--organization` is omitted, it is the first interactive question. Use the exact
organization name or UUID. A non-unique match stops rather than guessing.
The command resolves the actual UUID and the local company realm through the
organization's linked OIDC provider during the approved group lookup. Use `--realm NAME` to disambiguate multiple
local company providers. Remote/external identity providers cannot supply group
choices through the local Keycloak admin API.

After organization selection, supply the subscription name, answer yes/no for each
available group and model, and enter a token limit and window. The window prompt
defaults to `1m`; there is no default token budget. Enter `unlimited` explicitly
instead of a limit when intended. The selected limit/window applies separately to
each selected model. The command shows a plan before offering to apply it. Use
`--dry-run` with `--interactive` to suppress the apply offer.

Groups come from definitions, including groups with no members. Existing user
assignments are not a catalog, and neither this utility nor the realm command
inserts default group names. Create groups with [the group utility](groups.md) first.
The deployed provider backend accepts bare group names, so nested group paths are
excluded from subscription choices and rejected when supplied as flags.

## Flag-only preview and apply

```bash
uv run ag create subscription qe-standard-acme \
  --organization acme-corp --cluster ai-grid-hub \
  --group ai-grid-users --model opt-125m --token-limit 1000 --window 1m

# Add --apply to save the catalog entry and managed policy.
uv run ag create subscription qe-standard-acme \
  --organization acme-corp --cluster ai-grid-hub \
  --group ai-grid-users --model opt-125m --token-limit 1000 --window 1m --apply
```

Repeat `--group NAME` and `--model ID` for multiple selections. These must exist in
this organization's linked realm and the provider catalog respectively. On the updated
contract, subscription owner groups and managed policy subject groups must exactly match
the plain token group names, with the organization UUID stored separately. Qualified
`ORG_ID/group` owners or policies are rejected rather than accepted as equivalent.
Complete legacy connections retain their qualified policy groups. Preview/results show
`identity_contract`, expected `maas_groups` and `policy_groups`. The utility verifies
the company broker binding before provisioning; see [security compatibility](security-contract-update.md).
`--priority` defaults to `0`; `--description` is optional.

Token limits must be between 1 and 1,000,000,000. Windows accept 1–9999 followed by
`s`, `m`, or `h`, capped at `8784h` (366 days). `1d`, zero limits, and unlimited access
combined with a token limit/window are refused before any mutation. Use `--unlimited`
without `--token-limit` or `--window` for explicit unlimited access.

A matching existing subscription is reused without claiming ownership. Conflicting
groups, organization, models, limits, or other entitlement settings stop creation;
this command does not update existing subscriptions. Utility-created entries receive
an `ag-owner` metadata annotation. Both ownership readback and the managed policy's
group references are checked after creation. Failure may leave partial catalog state;
inspect the preview before retrying. No automatic rollback or mutation retry occurs.

## Removal

```bash
# Read-only preview.
uv run ag remove subscription qe-standard-acme \
  --organization acme-corp --cluster ai-grid-hub

# A terminal asks you to type acme-corp/qe-standard-acme.
uv run ag remove subscription qe-standard-acme \
  --organization acme-corp --cluster ai-grid-hub --apply

# Unattended deletion uses the exact organization alias/name shown in preview.
uv run ag remove subscription qe-standard-acme \
  --organization acme-corp --cluster ai-grid-hub \
  --apply --confirm-subscription acme-corp/qe-standard-acme
```

Removal requires the same organization and utility ownership. `--allow-unmanaged`
explicitly selects a reviewed existing subscription without that marker; it never
bypasses organization matching, confirmation, or version checks. The provider's
catalog version is passed with deletion, so a concurrent edit aborts removal.
A missing subscription is a no-op. The organization must still exist; cleanup does
not require its company realm or groups to remain available.

The backend removes the paired subscription/access-policy catalog entry. The utility
verifies subscription absence from the provider catalog and reports
`catalog-entry-absent`. It does not claim that Argo pruning, gateway withdrawal,
issued-key effects, or live CR cleanup have completed. Users, groups, organizations,
models, and unrelated subscriptions are retained. Review the effect on active users
before applying deletion.

See [shared configuration](cli/configuration.md) for environment YAML, connection
options, credential references, TLS and interactive defaults.

Creation uses CPA for organization/model operations and a separate read-only
Keycloak connection to discover company groups. Configure both targets when they
run on different clusters. Removal uses CPA only.

The private [audit log](audit.md) pins the organization UUID and selected
groups/models/limits. Replay requires fresh deletion confirmation.

## Validation boundary

On November 5, 2026, a live read-only preview resolved organization `acme-corp`, its
company realm and `ai-grid-users` definition, provider model `opt-125m`, and the expected
organization-qualified grant. Deployed console `5f0cdb2` and backend `064ebd3` matched
the API source used for implementation. No live subscription or policy was created
or deleted during development.

Offline tests cover isolation, validation, ownership, safe reuse, versioned deletion,
confirmation, pagination, and audit redaction. They support prerequisites for
`CPA-GIT-11` / `RHAI-19921` (`P0`, `Auto`, provider admin). They are not successful
execution of that case or `CPA-UI-12` / `RHAI-19922` (`P0`, `Partial`, `OQ-9`). Saved
catalog state is not proof of UI functionality, reconciliation, quota, or inference.
