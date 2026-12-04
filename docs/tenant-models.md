# List available tenant models

This is the default `--as tenant` path. Cloud provider admins use a separate
[provider inventory API](provider-inventory.md) through `--as provider`.

List models as the signed-in tenant administrator or ordinary tenant user:

```bash
uv run --extra ui ag get models --insecure
```

See [shared configuration](cli/configuration.md) for environment YAML, connection
options, credential references, TLS and interactive defaults.

The plain list shows model IDs, readiness, subscription names and endpoints when
returned by the backend. There is no pagination in the display. `ready: false` is
shown as `no`, not presented as evidence that the model is serving.

Aliases and an exact model lookup are supported:

```bash
uv run --extra ui ag list models --insecure
uv run --extra ui ag get model opt-125m --insecure
uv run --extra ui ag get models --insecure --output json
```

JSON output is an array of the returned model objects (`get model ID` returns the
single object), preserving returned model metadata. Browser results retain the native fields and add `id`,
`ready`, `url` and `owned_by` for the CLI's common display. `Running`, `Stop` and
`Unknown` map to true, false and unknown readiness. An empty successful response prints `No resources found.` on
stderr (or an empty JSON array) and exits 0. An unavailable exact ID, rejected authentication,
HTTP 403, malformed response or partial response is an error, not an empty success.
The utility preserves duplicate rows so it does not hide backend aggregation issues.

For an unattended API call, supply an existing end-user SSO token securely:

```bash
uv run ag get models \
  --user-token-env AI_GRID_USER_TOKEN --output json --insecure
```

There is no `--apply`: this command reads only. It does not read the provider catalog,
provision resources, request cluster-admin credentials, or override user/organization
claims. The backend decides visibility using the signed-in user's actual authorization.
An explicit gateway URL/configuration requires no cluster access. Optional endpoint
discovery remains a separate GET-only cluster operation.

The direct endpoint is `/maas-api/v1/models`; browser login uses
`/maas-portal/gen-ai/api/v1/aaa/models?sources=maas`, matching the web Model endpoints
page. The source filter selects only tenant-authorized MaaS models; it does not
request Kubernetes namespace or custom-endpoint inventory. Both go through the
[shared tenant authentication module](tenant-authentication.md). Use
`--session acme-alice` to reuse that user's browser across commands, including API-key
operations. Named sessions keep their window open; `--ephemeral` closes a fresh
browser after the command.

After upgrading from the older portal model endpoint, reload any running session
worker once:

```bash
uv run ag logout --session acme-alicem --insecure
uv run --extra ui ag login --session acme-alicem -i --insecure
uv run ag list models --as tenant --session acme-alicem --insecure
```

These examples use the development environment's explicit TLS override; use your
configured CA instead when available. A running worker keeps its original endpoint
guard until restarted. The utility reports that condition without silently
discarding the signed-in session. The older direct portal `/maas/api/v1/models`
route is not used as a fallback.

See [tenant authentication](tenant-authentication.md) for login and session reuse. The private audit records identity subject,
endpoint, request metadata, model count and replay arguments; it excludes authentication
material and model response bodies.

Offline utility checks support T-UI-02 / RHAI-19932 (P0, Auto, U-T-A1 and U-T-B1),
with reuse for tenant administrators. They are not product UI acceptance or proof
of live entitlement filtering, readiness, inference or tenant isolation.
