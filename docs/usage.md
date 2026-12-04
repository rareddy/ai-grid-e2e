# Fetch usage logs and recorded metrics

By default (`--as provider`) this uses the **cloud provider admin** identity: the
command calls the provider console's authenticated Perses relay and requires neither
tenant login, a browser, the `ui` extra nor an inference API key. `--as tenant` reads
as a signed-in tenant user instead; see [Tenant usage](#tenant-usage). Provider URL/context, token reference and CA settings
come from [shared configuration](cli/configuration.md).

```bash
# Last hour's summary by model and response type (the default).
uv run ag get usage
uv run ag get usage --since 1h --model smollm2-135m-instruct -o json

# Select individual usage-log records, most recent first.
uv run ag get usage --since 1d --limit 20 -o json

# Explicit --summary is also supported.
uv run ag get usage --summary --since 1h -o json

# One organization's recorded usage per user and model.
uv run ag get usage --organization-id ORGANIZATION_UUID \
  --since 1h --group-by user --group-by model -o json

# Reproducible absolute window; replace these example dates as needed.
uv run ag get usage --start 2026-11-08T18:00:00Z --end 2026-11-08T19:00:00Z
```

`ag list usage` is an alias. There is no positional resource name: use filters.
These are read operations; no `--apply` is required. Automation is the default.
`-i` allows existing provider connection prompts; it does not start tenant login.

## Connection and discovery

The utility reads `GET /api/v1/config` to find the enabled monitoring project, then
lists that project's saved datasources through `/perses/api/api/v1/projects/...`.
It selects a unique `LokiDatasource`. If several exist, specify `--datasource NAME`
from the reported list, or set a default in the environment file; the flag wins:

```yaml
provider:
  usage-datasource: usage-logs-all   # CPA's all-usage datasource
```

A combined hub (one that also runs MaaS) exposes both `usage-logs-all` and MaaS's
`usage-logs-multi-tenancy`, so a choice is required there. Python callers get the
same order from `Usage.discover(provider, datasource, environment=environment)`:
the explicit name, then `provider.usage-datasource`, then the only datasource. Names and project values are validated; datasource URLs,
secrets and responses are never printed or copied into local configuration.

All usage queries go through
`/perses/api/proxy/projects/PROJECT/datasources/DATASOURCE/loki/api/v1/query`
or `query_range` on the **provider console origin**. Redirects are refused and TLS
verification remains enabled. Provider permissions, Perses authorization, datasource
configuration and ingestion must all be available. A missing/disabled/forbidden API
fails explicitly, with no direct-service or tenant credential fallback.
See [API source research](metrics-api-research.md).

## Filters, windows and output

All filters match exactly; values are escaped as LogQL strings, not interpolated as
regular expressions or arbitrary queries.

| Option | Recorded field |
| --- | --- |
| `--model` | `model` |
| `--organization-id` | `organization_id`; use the CPA organization UUID |
| `--user-id` | `user_id`; availability depends on capture configuration. See [user identity in records](#user-identity-in-records) |
| `--subscription` | `subscription` as emitted in the logs |
| `--usage-cluster` | `cluster_name` as emitted in the logs |

`--cluster` selects the provider hosting cluster from environment configuration;
it is separate from the usage-record filter `--usage-cluster`.

### User identity in records

With the coordinated identity change (`ai-grid-cluster-gitops` PR #294 with
`ai-grid-provider-backend` PR #86), the MaaS collectors record `user_id` as the
URL-safe Base64 encoding of the JSON array `[identity_issuer, subject]`. The pair is
the broker's `iss` and `sub`, which identify the platform user. `organization_id`
and `user_id` are promoted Loki stream labels. Records written before the updated
collectors were deployed keep their earlier labels and values.

`--user-id` and `--group-by user` therefore use that opaque encoded value. A
company username, email address, `preferred_username` or the broker's generated
local username (a `${UUID}` storage handle) does not match it. Copy the value from
a record (`--limit N`) or a `--group-by user` summary. The utility neither decodes
nor constructs it: the exact JSON serialization is owned by the collector.

The default window is the last hour. `--since` accepts a positive integer followed
by `s`, `m`, `h`, `d` or `w`; the utility bounds every query to at most seven days.
Alternatively use `--start` and optional `--end` RFC3339 timestamps with a timezone
and whole-second precision. `--end` defaults to the current UTC second. The interval
is **(start,end]**, shared by summaries and log reads. JSON/YAML output is one
report object with the resolved bounds, filters, project, datasource, grouping, rows
and truncation flag. Text output prints the window on stderr and the rows as a table
on stdout (records: time, model, user, key, subscription, cluster, type, code and
total tokens; summaries: the grouping columns, type, requests and token totals).
Truncation is a stderr warning. `-o name` is refused because usage rows have no
resource names.

The default summary uses server-side LogQL aggregation over the entire requested window,
independently of log-list limits. Rows contain request counts by `response_type`
and recorded `tokens_total`, `tokens_prompt`, `tokens_completion` for `hit` events.
Missing token samples are `null`. Repeat `--group-by` to group by `model`
(default), `organization`, `user`, `subscription` or `cluster`. Missing grouping
labels remain empty strings so an attribution gap is visible. Queries share a fixed
time window but are separate reads: late ingestion can change results between them.

With `--limit N`, the command returns individual records containing only selected
timestamp, identity, model, response and token attributes. Raw log lines and unrelated
metadata are omitted. `--limit` is optional; supplying it selects the log view and
accepts 1–1000 records. The utility requests one extra
record to detect truncation, returns the requested limit and marks `truncated: true`
when more records exist. Narrow the window to inspect the rest; there is no pager.
`--summary` remains supported explicitly. `--group-by` works with the default or
explicit summary. Neither can be combined with `--limit`. `--view` is not a supported option.

Warnings, unexpected data, oversized responses and failed requests produce errors,
not an empty successful report. Responses are bounded to 16 MiB. A successful empty
result means no matching records were returned; it does not prove no traffic occurred.

## Interpretation and evidence

These are **recorded usage metrics**, not an independent billing calculation.
Missing capture, retention, collector delays or failures can omit records. Tokens
can be logged as fallback zero when the backend/stream did not report usage; zero
does not establish that inference consumed no tokens. A `cluster_name` can identify
the ingress/log producer rather than the inference spoke that served the request.
Use separate attribution evidence for serving-spoke checks.

This utility supports UA-01 (P0/Partial, RHAI-17191, OQ-2/OQ-11) and UA-02 (P1/Auto)
investigations. It does not prove exactly-once accounting, denial before execution,
UI coverage, tenant isolation or any unresolved acceptance contract.

Audit stores request paths/status, query-window/filter references, result counts,
truncation and replay arguments. It excludes raw LogQL, usage bodies, datasource
configuration, tokens and credentials. Replay pins the resolved absolute window and
datasource, although subsequent ingestion/retention can change the returned data.
Output includes potentially sensitive user/company metadata; keep saved output
under private, gitignored `.state/` or restricted Jenkins artifacts.

No new dependencies, MCP servers or skills are required for execution.

## Verification

Offline checks cover CPA-only authentication, escaped filters, discovery ambiguity,
time bounds, request/token aggregation, missing token samples, truncation, malformed
responses, warning/error handling, integer precision, private audit and replay.

A read-only live check on 2026-11-08 discovered project `redhat-ods-monitoring` and
datasource `usage-logs-all` through the CPA API using `--context ai-grid-hub`. The
20:19:26–21:19:26 UTC SmolLM window returned four `hit` records and 284 recorded
tokens (148 prompt, 136 completion). The log view returned two selected records and
correctly marked truncation. No inference was sent or resource changed. This checks
utility transport and output, not completeness, tenant isolation or UA acceptance.

## Tenant usage

`--as tenant` reads usage as the signed-in tenant user, through the same browser
session as other tenant commands (`--session`, `-i`, `--insecure`). It uses no
provider credentials.

```bash
# The signed-in user's own usage in the last hour, by model.
uv run ag get usage --as tenant --session alice-coke --insecure --since 1h

# The whole organization, per user (organization admins only).
uv run ag get usage --as tenant --session alice-coke --insecure \
  --scope organization --group-by user --group-by model
```

How it works, mirroring the portal's usage page:

- The MaaS UI backend's `GET /maas-portal/maas/api/v1/usage-dashboards` returns the
  user's usage dashboard and, for organization admins only, the admin dashboard
  after it (odh-dashboard `packages/maas/bff`, `usage_dashboards.go`). `ag` takes the
  Loki datasource each dashboard queries: the first for `--scope own` (default), the
  second for `--scope organization`. A non-admin asking for `organization` is refused.
- Queries go through the portal's Perses proxy,
  `/maas-portal/perses/api/proxy/projects/PROJECT/datasources/DATASOURCE/loki/api/v1/query[_range]`,
  with the user's session. Only those two Loki reads are allowed through the session.
- Behind it, maas-api's Loki proxy (`/v1/logs`) forces every query to the caller's
  organization, and the own-usage datasource (`only_user=true`) also to the caller.
  Filters can narrow results but cannot widen them.
- Summaries, `--limit`, `--group-by` and filters work as for the provider.
  `--datasource` is provider-only; `--scope` is tenant-only.

Requirements: the portal's usage dashboards (`maas-portal-usage-logs`,
`maas-portal-usage-logs-admin`) and their datasources must be deployed, and the user's
token must carry an organization (`org_id`), as a CPA-onboarded company user's does.
Browser sessions started before this feature need `ag logout --session NAME` and a new
login to load the updated endpoint guard.
