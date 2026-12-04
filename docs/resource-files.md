# Resource files

Use flags for individual operations, or pass a YAML/JSON resource document with
`-f`/`--filename`. For example:

```bash
ag create -f examples/resources/subscription.yaml --dry-run
ag create -f examples/resources/subscription.yaml --apply
ag get -f examples/resources/subscription.yaml --as provider -o json
ag remove -f examples/resources/subscription.yaml --dry-run
```

The file describes the resource; it contains no command verb, execution switches,
connection settings or deletion consent. Configuration and identity remain in
[shared configuration](cli/configuration.md). `ag create subscription NAME ...`
and other existing flag commands remain supported.

## Document format

```yaml
apiVersion: ai-grid.io/v1alpha1
kind: Subscription
metadata:
  name: acme-standard
  organization: acme-corp
spec:
  groups: [research]
  models: [opt-125m]
  tokenLimit: 1000
  window: 1m
```

The equivalent JSON is accepted by the same `-f` option:

```json
{
  "apiVersion": "ai-grid.io/v1alpha1",
  "kind": "Subscription",
  "metadata": {"name": "acme-standard", "organization": "acme-corp"},
  "spec": {
    "groups": ["research"],
    "models": ["opt-125m"],
    "tokenLimit": 1000,
    "window": "1m"
  }
}
```

Use `-f -` for stdin:

```bash
ag create --dry-run -f - <<'YAML'
apiVersion: ai-grid.io/v1alpha1
kind: Realm
metadata:
  name: acme-corp
YAML
```

One document/resource per invocation is supported. Directories, URLs, resource
lists, multi-document streams and YAML anchors/aliases are unsupported. Files are
limited to 1 MiB. Duplicate/unknown fields and command/document kind mismatches
are rejected. Resource fields come from either flags or the document; combining
resource flags/names with `-f` is rejected. Execution/authentication/output flags
may accompany `-f`. Explicit resource spelling also works, for example
`ag create realm -f examples/resources/realm.yaml --dry-run`.

These are ag resource documents, not Kubernetes CRDs. They use the existing utility
operations against Keycloak, CPA or the tenant API; Kubernetes does not store them.
The document's `apiVersion` describes this local file contract.

## Kinds and fields

Every document needs `apiVersion`, `kind` and `metadata.name`. `spec` is optional
when the operation needs only an identity. Fields below are case sensitive.
Examples are in [examples/resources](../examples/resources/).

| Kind | Additional metadata | Supported spec fields | Provision / cleanup |
| --- | --- | --- | --- |
| `Realm` | — | None | `create` / `remove` |
| `Group` | `realm` (required) | None | `create` / `remove` |
| `User` | `realm` (required) | `email`, `firstName`, `lastName`, `groups`, `roles`, `organization`, `passwordEnv`, `permanentPassword`, `verifyTestEmail` | `create` / `remove` |
| `Organization` | — | `domains`, `realm`, `issuer`, `brokerClientId`, `clientSecretName` | `create` / `remove` |
| `Subscription` | `organization` (required for create/remove) | `realm`, `groups`, `models`, `tokenLimit`, `window`, `unlimited`, `priority`, `description` | `create` / `remove` |
| `Model` | — | `uri`, `targetClusters`, `replicas`, `baseRefs`, `runtime`, `image`, `requests`, `limits` | `deploy` / `undeploy` |
| `APIKey` | — | `subscription`, `expiresIn`, `description` | `create` / `remove` |
| `Cluster` | — | None | Existing cluster `get` / `patch` only |

Array fields are `groups`, `roles`, `domains`, `models`, `targetClusters`,
`baseRefs`, `requests` and `limits`. Resource quantities use strings such as
`memory=8Gi` in `requests`/`limits`. `replicas`, `tokenLimit` and `priority` are
integers. `unlimited`, `permanentPassword` and `verifyTestEmail` are booleans.
New users always receive permanent passwords; omit `permanentPassword` or set it
to `true`. A value of `false` is rejected.

User emails are verified by default. `verifyTestEmail` is retained as a compatibility
property; omitting it or setting it to false does not disable email verification.
Other fields are strings. Empty User `groups: []` explicitly selects no groups.
Existing operation validation/defaults remain in force.

Model deployment requires `uri` and `targetClusters`. Subscription creation needs
`groups`, `models`, and explicit token budgets (`tokenLimit`/`window`) or
`unlimited: true`. The groups list is passed directly to CPA; no directory lookup
is required. Add `--groups-from-keycloak` outside the document to validate names
against the linked Keycloak realm. API-key creation requires `subscription`. Passwords use an
environment-variable reference; the API-key output path is the `--secret-file`
flag; `--overwrite-secret-file` is also an execution flag outside the document.
Organization broker clients/Secrets must already exist; `spec.realm` uses
`keycloak.url` from configuration. `spec.issuer` is an alternative for an existing
OIDC provider. See each command's guide for prerequisites.

`get -f` reads the resource identified by metadata. For models/subscriptions,
`--as provider` and `--as tenant` select their respective APIs. Removal and patch
also use metadata as the target; they do not apply `spec`. Thus one resource file
can be used for create, get and cleanup. These operations never reconcile desired
state automatically; there is no `ag apply` command.

## Patches

Keep JSON merge patches separate from resource documents:

```bash
ag patch model acme-opt-125m -p '{"spec":{"replicas":2}}' --dry-run
ag patch model acme-opt-125m --patch-file .state/model-patch.json --dry-run
ag patch -f examples/resources/model.yaml -p '{"spec":{"replicas":2}}' --dry-run
```

`-f` selects the target; `-p`/`--patch-file` supplies the patch. Existing permitted
fields, field masks, optimistic locking and readback checks remain in force.

## Execution, output and audit

Mutations preview by default. `--apply` executes; `--dry-run` forces a preview.
Deletion also requires exact confirmation through the existing `--confirm-*` flag.
For example, after reviewing the preview:

```bash
ag remove -f examples/resources/subscription.yaml --apply \
  --confirm-subscription acme-corp/acme-standard
```

Other resources have their own confirmation formats; organization deletion uses
its server-assigned UUID from preview. Protected resources, ownership/dependency
checks and cluster-change confirmation still apply. Files cannot authorize deletion.

`-f` does not change output format or exit codes; see
[output and exit codes](automation.md#output-and-exit-codes). Exit codes are 0 for
success, 1 for operation/file failure (including not found), 2 for argument usage
errors and 130 for interruption.
Sensitive local documents belong outside Git. Audit records retain file references
and a content hash, excluding document contents and credentials. Resolved replay
arguments still require fresh destructive consent.

Login, logout, list/usage commands and inference have no resource document input:

```bash
ag login --session acme-alice
ag list models --as tenant --session acme-alice -o json
ag get usage --since 1h -o json
ag query opt-125m --api-key-file .secrets/alice-inference.key --request-file .state/chat.json
```

Inference's `--request-file` remains the native OpenAI request body and needs no UI
runtime. Streaming prints JSON events and requires completion; a nonzero exit
means failure even if partial events were received. Requests are never retried.
