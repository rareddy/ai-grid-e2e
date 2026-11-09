# Command audit and replay

Every `ag` or `ai-grid` invocation appends JSON-lines events to
`.logs/ag-YYYY-MM-DD.log`, using the UTC date at invocation start. The entire `.logs/`
directory is gitignored separately from `.config/`. Files use mode `0600`; new log
directories use `0700`. Logging does not alter the CLI's JSON output.

Each invocation has a unique `command_id`. Events include UTC timestamps, the original
sanitized command, working directory, resolved target and plan, apply/preview decision,
result or error, and exit code. Internal `oc` invocations record arguments and exit
status; Keycloak requests record method, path, and HTTP status. Request starts are
recorded before sending, so an interrupted request can be distinguished from an
operation with a recorded response. A recorded request without a response has an
unknown outcome; inspect current state before retrying.

HTTP bodies, authentication headers, subprocess output, passwords, tokens, and broker
secrets are not recorded. Credential environment-variable names and Secret resource
names are references, not their values. Unsupported CLI options are redacted; credential
userinfo and query/fragment values are removed from URLs. Known credential environment
values are redacted too. Log files still contain environment/resource names and internal
addresses; review them before sharing. Library calls made outside the CLI are not
audited unless a caller establishes an audit context.

The log covers utility invocations and the operations they execute. It does not capture
unrelated shell commands, earlier sessions, or changes made directly in Keycloak/UI.
It is a local audit trail, not a tamper-proof compliance store. Concurrent CLI processes
append under a file lock on Linux/macOS; logs persist until you archive or remove them.
No automatic rotation beyond daily filenames or deletion is performed.

To group several invocations into a session:

```bash
export AG_SESSION_ID=acme-corp-onboarding
uv run ag create realm acme-corp --cluster ai-grid-hub --dry-run
uv run ag create realm acme-corp --cluster ai-grid-hub --apply
uv run ag remove realm acme-corp --cluster ai-grid-hub --dry-run
```

Without `AG_SESSION_ID`, each invocation is its own session. Override the directory
with `AG_AUDIT_DIR`, for example an access-restricted Jenkins workspace directory.
The CLI stops if it cannot open or write its audit log. A failure while recording a
response/end event can happen after an operation completed; inspect state before retrying.
For API-key creation, a post-response audit failure is delayed only long enough to
save the received one-time secret and ownership receipt. The command then fails
before readback or another network request; it never retries creation. A failure
before the request still prevents it. Storage failures can still require recovery.

Safe option names and argument shapes derive from the parser. Inline patch bodies
are marked omitted at registration; unknown options/values remain redacted.

`execution` events include `replay_argv` and a shell-quoted `replay_command` with resolved
interactive inputs and target settings. Preview commands retain `--dry-run`; applied
commands retain `--apply`. Exact-target consent is logged separately for lifecycle removals and disruptive
cluster patches, including missing or incorrect consent. Replay commands omit all
`--confirm-*` flags so destructive operations must be confirmed again. Credentials must still be available through the configured
environment variables, kubeconfig, or bootstrap Secret. Temporary login kubeconfig
paths are not embedded in the replay command. Configuration and referenced files must
remain available; rerun from the recorded working directory.

To display replay commands, if `jq` is available:

```bash
jq -r 'select(.event == "execution") | .replay_command' .logs/ag-*.log
```

Review the selected command and current target state before running it. Prefix it with
`uv run` when using this project's virtual environment. Replaying an applied command
performs writes again, so use `--dry-run` in place of `--apply` to inspect the new plan
first. Audit logs do not contain backups, credentials, HTTP payloads, or a full snapshot
of the old environment; replay repeats CLI intent rather than restoring previous state.

Subscription audit events also record the provider target and Connect API procedure
paths, with bodies and authentication omitted. Resolved replay commands pin the
organization UUID and selected groups/models/limits; provider tokens and temporary
login kubeconfigs are never included.

Tenant API-key commands record the server-authenticated user subject, gateway,
subscription, key ID and request method/path/status. They exclude SSO tokens, browser
cookies, request/response bodies and the one-time key secret. Key secrets go only to
the requested private output file; ownership metadata is separate under `.state/`.
API-key replay commands omit `--confirm-api-key`, requiring revocation confirmation
again. Browser replay reuses the selected verified session or asks for company-user
SSO when interaction is allowed; token replay needs the referenced end-user variable.

Tenant model-list events record the user subject, gateway, TLS setting, result count
and replay command. Model response bodies are excluded. The shared tenant sign-in
module records a rejected/missing-token sign-in decision without logging credentials.


Browser-session events record acquisition, verified subject, reuse, listing and local
logout. Replay retains the environment, session alias and TLS options. Browser-worker
stdout/stderr, socket payloads, OAuth URLs, cookies and tokens are excluded. Metadata
under `.state/browser-sessions/` contains scope and identity bindings only. `AG_SESSION_ID`
groups audit commands; it is independent of the browser `--session` selector. Activity
performed manually inside the retained browser window is not audited by this utility.


Automatic-login replay includes the username, password-variable reference, trusted
login origin, optional company broker alias and browser selection. Password values
and login form interactions are excluded. Headless login uses the same private audit
and session scope as manual login; account selection is verified through `/whoami`.

Tenant subscription-list events record the user subject, gateway, result count,
TLS setting and replay arguments. Returned inventory, model limits and group lists
are excluded from audit bodies. Session selection and credential references follow
the shared tenant authentication rules.

Organization commands audit their independent target, plan, outcomes and replay.
`--confirm-organization` is omitted from replay; removal requires fresh consent.
Organization/IdP responses and broker client secrets are excluded. Provider organization
listing records only request metadata, counts and a provider-scoped replay command.
Organization lifecycle uses CPA alone. Its private local creation receipts are under
`.state/organizations/`; audit/replay retain only CPA targets and configuration/Secret
references. They never include IdP JSON contents or retrieve broker secrets.
Subscription organization lookups are CPA requests. Only `--groups-from-keycloak`
adds read-only directory discovery and its sanitized request metadata. Replays retain
the selected group names and that option when used. Default creation and removal
perform no Keycloak requests.

Patch events retain target, fields, version and SHA-256; raw inline JSON and patch
contents are excluded. Replay preserves `--patch-file` references; keep the reviewed
file available and check its digest. Inline patches are redacted and need to be
supplied again. Cluster replay omits destructive confirmation and requires fresh
consent. Inference records request/response status and streaming mode, never
prompts, generated output or API-key values. Key inventory exposes only selected
metadata and audits the verified subject/count. Directory/provider reads audit
transport metadata without storing returned users or inventory bodies.

Provider usage reads audit request paths/status and result counts, not LogQL or
usage response bodies. Resolved replay records absolute start/end times, filter
references, datasource, grouping/summary selection and log limit. Retained logs can change with
late ingestion or retention, so replay reproduces the query, not a frozen snapshot.
