# Create and remove subscriptions

`ag create subscription` resolves an **organization name or UUID** through the
cloud provider admin (CPA) `Tenants/List` and `Tenants/Get` APIs. Supply group names
directly with repeated `--group NAME` flags, a resource file's `spec.groups`, or
interactive text input. Model choices come from the provider catalog.

Creation and removal use CPA. The backend writes the subscription and its managed
`<id>-policy` access policy to Git; Argo CD then delivers them.

## Subscription names and IDs

Since provider backend `4bd4ed6` (2026-11-12), the name you give is a requested
base: the backend always appends `-` and a generated 6-character suffix, so
`acme-standard` becomes an ID such as `acme-standard-x7k2pq`. A recreated
subscription therefore never reuses an earlier identity or its API keys. The
requested name is at most 49 characters.

- `ag create subscription` saves the requested name in the
  `openshift.io/display-name` annotation and reports the generated
  `Subscription ID` (`subscription_id` in JSON).
- `get`, `patch` and `remove` accept the exact ID or the requested name. A requested
  name matching several subscriptions stops and lists their IDs; use the exact ID.
  Subscriptions this utility created before it set the display name are found by
  their ag ownership marker and the generated suffix.
- Tenant APIs (subscription lists, API-key creation) use the generated ID.
- Re-running the same create finds the existing subscription and reports it
  unchanged. The same requested name in another organization is a separate
  subscription.
- Create sends a `request_token`. If its answer is lost, the utility looks for the
  subscription carrying this run's ownership marker instead of creating another;
  it never resends the write. These commands do
not create directory groups, assign users, or deploy models. Supplied group names
must match the names emitted in users' tokens; manual mode does not check the IdP.
This supports customer directories such as LDAP or an external OIDC IdP without
requiring Keycloak directory access.

## Interactive use

```bash
uv run ag create subscription --organization acme-corp --cluster ai-grid-hub -i
```

If `--organization` is omitted, it is the first interactive question. Use the exact
organization name or UUID; ambiguous matches stop. Enter the subscription name,
then group names separated by commas or spaces. Supply flags to skip those prompts.
Select models and enter a token limit/window, or enter `unlimited` explicitly.
The window prompt defaults to `1m`; there is no default token budget. Limits apply
separately to each selected model. The command previews changes before offering to
apply. Add `--dry-run` to suppress that offer.

Without `-i`, no resource-input prompts occur: provide the group names, models and
limits through flags or a [resource file](resource-files.md).

## Optional Keycloak group choices

```bash
uv run ag create subscription acme-standard --organization acme-corp \
  --groups-from-keycloak -i

# Validate explicit group names against the linked realm instead of prompting.
uv run ag create subscription acme-standard --organization acme-corp \
  --groups-from-keycloak --group research --model opt-125m \
  --token-limit 1000 --window 1m --dry-run
```

`--groups-from-keycloak` opts into the approved read-only Keycloak exception.
The CLI uses the CPA organization UUID to read its IdP association, select the
linked local company realm, validate broker/group claims, and read group definitions
including groups without members. With `-i`, choose yes/no from the complete list;
without `-i`, provide repeated `--group` flags. Explicit names are validated against
the discovered definitions. A failed lookup stops; it does not fall back to manual
entry. Use `--realm NAME` to disambiguate linked local realms. No groups are hardcoded.

Only this option requires a separate limited directory reader:
`AI_GRID_DIRECTORY_READ_TOKEN`, a dedicated `--token-env` reference, or
`--client-id directory-reader --auth-realm saas --client-secret-env AI_GRID_DIRECTORY_SECRET`.
The shared administrator token, password and bootstrap Secret are not fallbacks.
Configure Keycloak and CPA separately when hosted on different clusters; see
[directory authentication](cli/configuration.md#directory-discovery-and-credentials).
A configured Keycloak deployment alone never enables discovery. Removal does not
connect to Keycloak.

## Flag-only preview and apply

```bash
uv run ag create subscription acme-standard \
  --organization acme-corp --cluster ai-grid-hub \
  --group ai-grid-users --model opt-125m --token-limit 1000 --window 1m

# Add --apply to save the catalog entry and managed policy.
uv run ag create subscription acme-standard \
  --organization acme-corp --cluster ai-grid-hub \
  --group ai-grid-users --model opt-125m --token-limit 1000 --window 1m --apply
```

Repeat `--group NAME` and `--model ID` for multiple selections. Models must exist in
the provider catalog. Groups are supplied unchanged as bare names; nested paths are
rejected. On the current flat-group contract, token groups and CPA owner-group
input/readback use bare names, with the organization UUID stored separately.
CPA internally qualifies managed-policy subjects as `ORGANIZATION_UUID/group-name`.
The utility verifies those exact subjects for both flat and legacy connections;
plain policy subjects are not interchangeable with flat token claims.
Preview/results show `identity_contract`, expected
`maas_groups` and `policy_groups`.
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
If creation previously reported a policy verification failure because it expected
bare policy subjects, rerun the same command with this version. A matching existing
subscription and qualified policy are reused without writes or ownership changes.

## Python library

The lifecycle library takes the supplied group list and never opens Keycloak.
Using an existing authenticated provider client:

```python
from ai_grid_e2e.subscriptions import SubscriptionOptions, apply_subscription, plan_subscription

options = SubscriptionOptions(
    name="acme-standard",
    organization="acme-corp",
    groups=["research", "engineering"],
    models=("opt-125m",),
    token_limit=1000,
    window="1m",
)
preview = plan_subscription(provider, options).summary()
# Apply after reviewing the preview:
result = apply_subscription(provider, options)
```

See [Python provider setup](automation.md#provider-environment-resolution) to obtain
`provider`. `remove_subscription(provider, options)` uses the same CPA client.
The optional CLI discovery is separate from these lifecycle functions; callers
handling a legacy connection can explicitly select `identity_contract="legacy"`.

## Removal

```bash
# Read-only preview.
uv run ag remove subscription acme-standard \
  --organization acme-corp --cluster ai-grid-hub

# With -i, type acme-corp/acme-standard when prompted.
uv run ag remove subscription acme-standard \
  --organization acme-corp --cluster ai-grid-hub --apply -i

# Unattended deletion uses the exact organization alias/name shown in preview.
uv run ag remove subscription acme-standard \
  --organization acme-corp --cluster ai-grid-hub \
  --apply --confirm-subscription acme-corp/acme-standard
```

`NAME` may be the requested name or the generated ID. Removal requires the same
organization and utility ownership. `--allow-unmanaged`
explicitly selects a reviewed existing subscription without that marker; it never
bypasses organization matching, confirmation, or version checks. The provider's
catalog version is passed with deletion, so a concurrent edit aborts removal.
A missing subscription is an error (`subscription "NAME" not found`, exit 1) unless
`--ignore-not-found` is given. The organization must still exist; cleanup does not
require its company realm or groups to remain available.

The backend removes the paired subscription/access-policy catalog entry. The utility
verifies subscription absence from the provider catalog and reports
`subscription/ID removed` (JSON `status`: `catalog-entry-absent`). It does not claim that Argo pruning, gateway withdrawal,
issued-key effects, or live CR cleanup have completed. Users, groups, organizations,
models, and unrelated subscriptions are retained. Review the effect on active users
before applying deletion.

See [shared configuration](cli/configuration.md) for environment YAML, connection
options, credential references, TLS and interactive defaults.

Creation uses CPA alone unless `--groups-from-keycloak` is selected. Removal uses CPA only.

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
