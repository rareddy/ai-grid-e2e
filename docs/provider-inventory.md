# Read provider models, subscriptions and organizations

For provider monitoring query endpoints and tenant usage API limitations, see
[metrics and usage API findings](metrics-api-research.md). Recorded usage summaries
and logs are available through [ag get usage](usage.md).

Python fixtures can use [provider environment resolution](automation.md#provider-environment-resolution)
without constructing CLI arguments.

Select the cloud provider admin API explicitly:

```bash
uv run ag get models --as provider
uv run ag get subscriptions --as provider
uv run ag get model MODEL_ID --as provider
uv run ag get subscription SUBSCRIPTION_ID --as provider --output json
uv run ag list organizations
uv run ag get organization 'Grid Tenant 1' --output json
```

`list` aliases `get`; singular and plural resource names work with an optional exact
ID. Omit the ID to read the full platform catalog. Provider model output shows ID,
catalog phase, `STATE` (serving on every placed cluster, from `status.state`),
`MAAS` (MaaS publication summary across ingress clusters, from `status.maas`),
artifact URI and `MESSAGE` (`status.maasMessage`, else `status.message`, saying why a
model is unavailable or failed). Enum prefixes are dropped (`MODEL_STATE_READY`
shows as `READY`); `-o json` keeps the full status, including per-cluster
`clusters[]` and per-ingress `ingress[]` entries. Per the backend's
`model_type.proto` at `cd03b7f` (enums `ModelState`, `ModelMaasState`; not yet seen
live by this utility), a model routed by MaaS but covered by no subscription reports
`AWAITING_SUBSCRIPTION`. Subscription output shows ID, organization ID,
groups, models and returned token limits. Missing limits are labelled `not returned`;
`unlimited` requires an explicit backend value. Catalog phase does not establish
live model readiness or inference availability.

The contract reference includes GitOps `main` plus
[PR #294](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/pull/294) and backend
[PR #86](https://github.com/ai-grid-cloud/ai-grid-provider-backend/pull/86) (`7e848ea`,
including `cd03b7f`). The coordinated GitOps checkout `595a1e2` pins this backend;
confirm the deployed image before relying on these newer status fields.

Organizations are provider-only and default to provider scope. Their API resource
is `Tenants`; lookups accept an exact organization name or UUID. Organization
creation/removal uses the separate [organization utility](organizations.md).

See [shared configuration](cli/configuration.md) for environment YAML, connection
options, credential references, TLS and interactive defaults.

Provider reads use Connect JSON calls to `/ai_grid.v1.Models/List` or
`/ai_grid.v1.Subscriptions/List`; exact IDs use `Get`. These read procedures use HTTP
POST without mutating resources. All API pages are fetched with a bounded limit;
the display has no paging. Reported inconsistent page totals fail rather than
silently returning a partial inventory. JSON output is an array of native provider
resource objects for lists and the single native object for an exact lookup,
preserving returned fields and duplicates. A missing exact ID exits 1
(`KIND "ID" not found`). Exact lookups return only the resource object, not related policies or
model registrations in the `Get` envelope.
Organization reads use `/ai_grid.v1.Tenants/List`, matching an optional exact name or
UUID against the completed inventory. Resolved audit replay uses the selected UUID.

The default remains `--as tenant`: tenant APIs use the selected domain user's
session/token and backend visibility. `--as provider` rejects tenant-only flags such
as `--session`, `--user-token-env` and `--insecure`; tenant mode rejects provider
connection flags. Neither path falls back to the other's credentials.

Private audit events include API request metadata, counts and resolved replay
arguments with `--as provider`. Tokens and resource bodies are excluded. These are
catalog reads, not evidence of reconciliation, quota enforcement or tenant isolation.
