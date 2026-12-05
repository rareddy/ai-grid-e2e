# Inventory, patches and inference

Use `ag list RESOURCES` for inventory and `ag get RESOURCE NAME_OR_ID` for an exact
lookup. `get` and `list` retain their existing aliases. Configuration and credentials
follow [command identities](command-identities.md).

## Tenant API keys and inference

```bash
uv run --extra ui ag list api-keys --session acme-alice
uv run --extra ui ag get api-key alice-inference --session acme-alice
```

These commands use the shared tenant login/session and list the caller's own keys.
A name must match exactly and uniquely; an ID also works. Output contains selected
metadata only. Neither the key secret nor a hash is returned. Listing does not
require the utility ownership receipt used for revocation.

Save an OpenAI chat request in a private, gitignored file:

```json
{"messages":[{"role":"user","content":"Say hello."}],"max_tokens":32}
```

```bash
uv run ag query smollm2-135m-instruct \
  --api-key-file .secrets/alice-inference.key --request-file examples/hello.json
uv run ag query smollm2-135m-instruct \
  --api-key-env ACME_API_KEY --request-file examples/hello.json --stream
```

`query` sends the request directly to `tenant.url` (or `--tenant-url`) at
`/v1/chat/completions`, with the model ID in the JSON body. It uses API-key
authentication only: no UI extra, Playwright, browser, login, SSO token or session
is required or used. Configured tenant identities/password references are ignored.
The key's subscription controls model access and quota. `-i` prompts only for a
missing gateway URL; without it, missing configuration fails without prompting.

For a deployment with a different inference path, provide `--endpoint MODEL_BASE_URL`.
It must share the configured gateway's HTTPS origin. The CLI appends
`/v1/chat/completions`, or `/chat/completions` when the base already ends in `/v1`;
a complete chat URL works. Redirects to login or any other URL are refused.

Key files must be private (mode 0600). `--api-key-env` names an environment/Jenkins
credential variable; never pass the secret as a command-line value. TLS uses the
tenant CA configuration; `--insecure` explicitly opts out for a test deployment.
Redirects are refused. Inference sends a real, potentially billable request and
has no preview or automatic retry. Output contains the JSON response; streaming
prints one JSON object per SSE event and requires the final `[DONE]`. Responses
are bounded to 16 MiB. Keep redirected output in private artifacts.

Failures distinguish certificate verification, DNS/connection errors, timeouts,
HTTP protocol failures and invalid JSON without printing raw exceptions or payloads.
A certificate hostname mismatch requires a certificate covering the gateway hostname
or the correct gateway address; adding a CA alone cannot fix a hostname mismatch.
For an explicitly chosen test deployment, add `--insecure` to bypass verification.
The utility never retries automatically; a timeout can occur after the server has
processed the request.

## Provider patches

Use `ag patch RESOURCE NAME -p JSON` or `--patch-file FILE`. Only `--type merge`
is supported: JSON objects merge, arrays replace completely, and `null` removes
a field. JSON Patch and Kubernetes strategic merge are not supported. Use the
provider's camelCase JSON field names.

```bash
# Preview; add --apply to save. --dry-run always previews.
uv run ag patch subscription acme-standard \
  -p '{"spec":{"owner":{"groups":["research","engineering"]}}}'
uv run ag patch subscription acme-standard --patch-file .state/subscription-patch.json
uv run ag patch model acme-opt-125m -p '{"spec":{"replicas":2}}'
uv run ag patch organization acme-corp \
  -p '{"metadata":{"name":"acme-research"},"spec":{"domains":["example.test"]}}'
uv run ag patch organization acme-corp \
  -p '{"spec":{"identityProvider":{"config":{"clientSecretSecretName":"acme-corp-broker-v2"}}}}'
```

Provider connection options/configuration are shared with
[provider inventory](provider-inventory.md). These commands use provider
credentials and never a tenant browser session. `-i` offers apply confirmation;
otherwise automation is the default.

| Resource | Supported patch fields |
| --- | --- |
| `subscription` | `spec.owner` (users/groups), `spec.modelRefs` (models and their token limits), `spec.priority` |
| `model` | `spec.model` (artifact URI), `spec.replicas`, `spec.baseRefs`, `spec.runtime`, `spec.router`, `spec.main` (image, environment and resources), `spec.scaling`, `spec.placement`, `spec.rollout` |
| `organization` | `metadata.name` (lowercase DNS name), `spec.domains` (at least one), `spec.identityProvider` (add or change in place; removal refused) |
| `cluster` | `metadata.labels`, `metadata.annotations` |

A subscription model/limit replacement looks like:

```json
{
  "spec": {
    "modelRefs": [
      {"name":"acme-opt-125m","tokenRateLimits":[{"limit":"1000","window":"1m"}]}
    ]
  }
}
```

For placement, use the model deployment's provider representation, for example:

```json
{"spec":{"placement":{"labelSelector":{"matchExpressions":[{"key":"name","operator":"In","values":["inf-spoke"]}]}}}}
```

Use `ag get model NAME --as provider -o json` to inspect the current representation.
Placement changes require an explicit nonempty `name In` selector and dynamically
verified eligible inference targets. Replicas and scaling must be patched separately.
Nested object patches preserve
siblings, including the subscription's existing owner users. Ownership receipts,
resource identity, organization binding and status cannot be patched through these
fields. Seeded/shared organizations are protected.

An organization's `spec.identityProvider` patch merges into the stored IdP, so
`{"config":{"issuer":...}}` keeps the other OIDC settings exactly as CPA returned
them. Keys the patch supplies must be API IdP fields (Secret references only); the
merged IdP must still have the required OIDC fields and HTTPS endpoints. Added IdPs
receive CPA defaults. Explicit null resets of `title`, `enabled`, `defaultScopes`
and `validateSignature` restore their defaults; patched strings are trimmed as CPA
stores them. Untouched stored fields are preserved. `enabled` must remain true;
`validateSignature` must be boolean. Empty IdP patch objects are refused.
Removing the IdP (`null`) is refused. The preview carries a `warnings` entry because
the change affects every member's sign-in.

CPA contract reference: GitOps `main` plus [PR #294](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/pull/294)
and backend `cd03b7f` plus [PR #86](https://github.com/ai-grid-cloud/ai-grid-provider-backend/pull/86)
(`7e848ea`). The coordinated GitOps checkout at `595a1e2` pins that backend image;
this is source verification, not deployed-image or live-write validation.
Per `tenant_type.proto` and `identity_provider.go`, CPA changes the IdP in place, keeping the organization, its
UUID and members; it refuses removal, an issuer change after anyone has signed in
through the IdP, a missing broker Secret or one without `client-secret`, and an
issuer its discovery document does not name. The broker Secret must already exist
in CPA's `AI_GRID_IDP_SECRET_NAMESPACE`.

Every update reads the current version, sends an explicit field mask with
optimistic locking, and reads back the modified fields. A conflict fails without
retrying. A successful save verifies catalog state; it does not establish serving
readiness, routing convergence, quota propagation or rollout completion. Changes
to a subscription can affect existing API keys. Keep acceptance checks separate.

Previews identify the target, fields, version and patch SHA-256. They omit patch
values because runtime settings can contain credentials. Review the input file
before applying. Keep sensitive patch files under `.state/` or another private,
gitignored location. Audit retains file references/digests, not inline JSON.

## Directory inventory and user grants

```bash
uv run ag list realms
uv run ag get realm acme-corp
uv run ag list users --realm acme-corp
uv run ag get user bob --realm acme-corp
uv run ag list groups --realm acme-corp
uv run ag get group research --realm acme-corp
uv run ag patch user bob --realm acme-corp \
  -p '{"groups":["research","engineering"],"roles":["users"]}'
uv run ag patch user bob --realm acme-corp -p '{"enabled":false}' --apply
uv run ag patch user bob --realm acme-corp -p '{"enabled":true}' --apply
```

These commands use Keycloak administration credentials, separate from provider
OpenShift credentials and tenant SSO. An explicitly supplied delegated directory
token must carry the required Keycloak permissions; a MaaS `admins` role grants
none of those permissions. The existing provisioning credential discovery remains
available. No tenant session is promoted to directory administrator.

`groups` replaces the user's direct group memberships with existing exact relative
group paths. `roles` replaces only `users`/`admins` assignments on the company
realm's `saas-broker` client; unrelated roles remain. Omit either field to preserve
it, or supply an empty array to remove those assignments. `enabled` is a boolean.
The plan's directory state is rechecked before writes; changes since preview stop
application. Keycloak offers no atomic multi-resource lock, so a later failure can
leave partial changes. Inspect before retrying. Python callers use
[`plan_user_patch` and `apply_user_patch`](automation.md#directory-inventory-and-user-patches-from-python)
with the same safeguards.
All requested definitions are checked before writing. The command previews unless
`--apply` is supplied or interactive confirmation is accepted.

Shared/administration realms and administration/service accounts are protected.
User email, verified-email state, password and ownership attributes are preserved.
Keycloak has no optimistic version lock here; the utility detects changes before
writing and reads back grants/state, but cannot make several directory operations
atomic. A failure can leave a partial update: inspect before retrying. Disabling
a user or removing groups/roles does not revoke issued API keys or promise immediate
invalidation of existing tokens. Existing-key offboarding behavior remains OQ-3/OQ-4
in the test plan.

## Grid membership

```bash
uv run ag list clusters
uv run ag list clusters --type ingress
uv run ag list clusters --type inference
uv run ag list clusters --type combined
uv run ag get cluster inf-spoke
# Join an already imported spoke to the Grid; preview first:
uv run ag patch cluster inference-east \
  -p '{"metadata":{"labels":{"ai-grid/enabled":"true","ai-grid/role":"inference"}}}'
# Leave the Grid; this does not delete the OpenShift cluster or ManagedCluster:
uv run ag patch cluster inference-east \
  -p '{"metadata":{"labels":{"ai-grid/enabled":null}}}'
```

These are provider operations. Cluster IDs come from the provider's ManagedCluster
inventory and may differ from local kubeconfig context names. Cluster label changes
require exact `--confirm-cluster NAME` alongside `--apply` when capacity changes.
Updates that withdraw a deployed model placement or disable its selected inference
capacity are refused, including when its name selector still matches; unrelated models
and subscriptions do not block ordinary metadata updates. Incomplete placement
information blocks capacity withdrawal conservatively. The hub and last available ingress are protected. The backend
also enforces its placement/dependency checks. Use designated disposable spokes;
shared-service changes require an agreed maintenance window. Cluster patches
support the provider's `ai-grid/*` metadata keys and the `location` label; other
keys are preserved and backend validation rejects unauthorized changes.

Cluster reads accept `--type ingress`, `--type inference` or `--type combined`.
Ingress/inference filters include clusters labeled `ai-grid/role=combined`;
`combined` selects only combined-role clusters. Without a filter, all provider clusters
are returned. Type filtering uses provider metadata and does not establish
enablement, readiness or placement eligibility. Python callers use
`provider_resources.cluster_items(provider, cluster_type="inference")`.

Company users and groups belong to the external IdP. Use the reference-Keycloak
`list users`/`list groups` utilities for directory inventory, or the customer's own
IdP tools. CPA organization operations do not list or delete those users/groups.
A subscription's `spec.owner` shows entitlement references, which are not proof
of current resolved membership.
Creating/deleting actual clusters and provisioning their infrastructure are outside
these Grid-label operations.

## Verification scope

Offline tests cover merge preservation, locks/conflicts, preview safety, readback,
user grant replacement, credential separation, metadata filtering, streaming and
sanitized errors. Live read-only verification covered provider cluster inventory
and a model patch preview. No live patch, organization deletion, tenant login or
inference was performed for this change. These utilities support the test plan;
their unit tests do not mark UI journeys or release cases as passed.

No new Python dependencies or MCP skills are required. Inference needs only the base
HTTP dependencies. Other tenant utilities using browser sign-in follow the
[headless prerequisites](headless-authentication.md).
CI needs the appropriate scoped credentials, trusted endpoints, private files and
an explicit command invocation; the ordinary Jenkins pipeline remains offline.
