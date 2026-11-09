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

JSON output is an OpenAI-style `{"object":"list","data":[...]}` object preserving
returned model metadata. An empty successful response prints an explicit empty-list
message (or an empty JSON array). An unavailable exact ID, rejected authentication,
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

The direct endpoint is `/maas-api/v1/models`; browser login uses the tenant portal
backend at `/maas-portal/maas/api/v1/models`. Both go through the
[shared tenant authentication module](tenant-authentication.md). Use
`--session acme-alice` to reuse that user's browser across commands, including API-key
operations. Named sessions keep their window open; `--ephemeral` closes a fresh
browser after the command.
See [tenant authentication](tenant-authentication.md) for login and session reuse. The private audit records identity subject,
endpoint, request metadata, model count and replay arguments; it excludes authentication
material and model response bodies.

Offline utility checks support T-UI-02 / RHAI-19932 (P0, Auto, U-T-A1 and U-T-B1),
with reuse for tenant administrators. They are not product UI acceptance or proof
of live entitlement filtering, readiness, inference or tenant isolation.
