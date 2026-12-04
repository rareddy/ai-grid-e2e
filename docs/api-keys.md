# Tenant API keys

Create and revoke MaaS keys as a company/domain user. These commands use tenant
SSO, independently of the administrator credentials used by the other utilities.
The server derives the user, organization, groups and permissions from the login.
There are no identity overrides or Kubernetes-token fallbacks.

## Interactive company login

Install the optional browser runtime once:

```bash
uv sync --frozen --extra dev --extra ui
uv run --extra ui python -m playwright install chromium
```

`--extra ui` installs Python packages; Chromium is a separate download. Repeat the
browser installation command after Playwright upgrades if the CLI reports a missing
executable. Startup errors distinguish a missing browser or desktop from portal TLS
failures, without exposing login URLs or OAuth parameters.

For TLS failures, check that the gateway certificate covers the public `tenant.url`
hostname. A service-serving certificate limited to internal `.svc` names must be
replaced with a certificate valid for the public gateway hostname. Adding CA trust
alone cannot correct a hostname mismatch.

Configure `tenant.url` under your environment's selected context, or pass the gateway URL:

```bash
uv run --extra ui ag create api-key alice-inference \
  --tenant-url https://maas.apps.example.com --interactive
```

`-i` offers configured login defaults for confirmation or editing, and collects missing
details. Choose password login for automation or `browser` for manual federation.
Use `--session acme-alice` consistently for this user, or choose an alias when prompted.
The selected session is reused if valid. With manual browser login, select your company
identity provider and sign in with the domain user. Complete verification or MFA
if requested. The command detects the
return to the portal and verifies your signed-in identity automatically. No terminal
acknowledgement is needed. The browser stays open for subsequent commands; cookies
and tokens are not exported to session metadata. Use `--ephemeral` for a fresh browser
that closes afterward, or `ag logout --session acme-alice` for local cleanup. Browser
sign-in waits up to five minutes; use `--login-timeout 600` to allow ten minutes.
A graphical desktop is required for this login mode.

The command reads the signed-in identity and lists accessible subscription names.
If only one is available it is selected automatically; otherwise answer yes/no for each
until you accept one (no typing). Review the preview, then choose whether to create.
Expiration defaults to `30d`; `--expires-in 8h` changes it. The maximum comes from the
running tenant API. The key is bound to one subscription and its current entitlements.

The one-time secret goes to `.secrets/alice-inference.key`, mode `0600`. Its directory uses
`0700`. Use `--secret-file PATH` for a different new file in a private directory.
Existing files are preserved by default. Secrets are never printed or logged.
To replace an existing private file when creating a new key, explicitly add
`--overwrite-secret-file`:

```bash
uv run --extra ui ag create api-key alice-inference --session acme-alice \
  --subscription acme-standard --expires-in 1d \
  --secret-file .secrets/alice-inference.key --overwrite-secret-file --apply
```

This also applies to the default secret path when `--secret-file` is omitted.
The existing target must be your private regular file; symlinks, directories and
files readable by other users are refused. The new secret is written and flushed
to a mode-0600 temporary file before atomic replacement. A failed creation request
preserves the old file. If saving succeeds but replacement fails or the target changed during
creation, the error identifies the private `.pending` file holding the new secret;
preserve it and inspect current keys before retrying. Replacement does not revoke
the previous file's remote API key.

A matching active owned key is still reused without minting or rewriting files:
the overwrite option cannot recover its original secret or rotate that key.
Without the option, an existing output stops creation before a new key is minted.

## Unattended use

Provide a short-lived **end-user SSO access token** from the normal shared-realm
login, including its company identity. Inject it through a protected CI credential
variable; do not place a literal token in the command, configuration or Jenkinsfile.
An inference API key, OpenShift token, or administrator-minted impersonation token
is not the credential for this operation. Password grants are not enabled by this tool.

For future unattended browser suites with multiple users and organizations, see
[headless authentication setup and design](headless-authentication.md). The current
CLI supports named sessions and automatic headless Chrome login for controlled
Keycloak users. Configure `tenant.login-origin`, then use `ag login --session acme-alice
--username alice@acme.corp --password-env ACME_ALICE_PASSWORD` before
running key commands with that session. Credential options can also be given directly
to create/remove commands, or stored as references under `tenant.identities` keyed
by session name.
A live session can also be reused without prompts by supplying
`--session acme-alice` without `--interactive`; expired or closed sessions need
configured or supplied username/password references to log in again.

```bash
uv run ag create api-key alice-inference \
  --tenant-url https://maas.apps.example.com \
  --user-token-env AI_GRID_USER_TOKEN \
  --subscription acme-standard --expires-in 7d --apply
```

Without `--apply`, commands preview only. `--interactive` offers to apply;
`--dry-run` always prevents changes. Applied text output is `api-key/NAME created` and
the secret file path; `-o json|yaml|name` follow the
[common output contract](automation.md#output-and-exit-codes).

## Remove a key

Preview removal using the original name or the ID returned at creation:

```bash
uv run --extra ui ag remove api-key alice-inference \
  --tenant-url https://maas.apps.example.com --interactive
```

Sign in as the same user. Revocation requires typing the exact key ID. For CI:

```bash
uv run ag remove api-key KEY_ID \
  --tenant-url https://maas.apps.example.com \
  --user-token-env AI_GRID_USER_TOKEN --apply --confirm-api-key KEY_ID
```

Removal soft-revokes the key and reads its status back. It preserves the subscription,
user, realm and local secret file. Existing inference authorization caches may delay
denial; readback does not establish that inference is already denied.

Ownership metadata lives under gitignored `.state/api-keys/`, separately scoped by
gateway and the server-authenticated user subject. Keep it for cleanup and reuse the
same directory in CI (`--state-dir PATH`). Only keys created by this utility for that
user are removable; there is no unmanaged-delete override. A tenant administrator's
ability to see other users' keys does not let this utility remove them.
A repeated create reuses its active owned key and cannot recover its original secret.
Names must be unique within the visible key inventory; use the exact ID when removing
keys with duplicate names. Removing a key that is missing from, or inaccessible in,
the user's inventory fails with `api-key "NAME" not found` (exit 1) unless
`--ignore-not-found` is given; it does not claim that such a key is globally deleted.

Creation is not retried after a timeout: the server might already have created the
key. The reserved output file remains, possibly empty. Inspect the portal's keys
before retrying; a lost one-time secret cannot be retrieved. If post-create readback
fails, the saved secret and creation ownership record allow follow-up inspection
and removal. Keep `.state/` and `.secrets/` private and out of build artifacts.

For a stable location across working directories, set absolute `AG_STATE_DIR` and
`AG_SECRETS_DIR`. They change default inventory and key-output roots; explicit
`--state-dir` and `--secret-file` still win. Existing files are not moved.

See [shared configuration](cli/configuration.md) for environment YAML, connection
options, credential references, TLS and interactive defaults.

The token transport uses `/maas-api/v1`; browser sessions use the portal BFF at
`/maas-portal/maas/api/v1`. API responses, bodies, credentials and key material are
excluded from the private `.logs/` audit. Logs include request metadata, IDs, outcomes
and replay references. A post-response audit failure preserves the one-time secret
and ownership receipt before stopping; no creation retry or readback follows it.
Ownership files use strict private regular-file reads and validated records;
symlinks and corrupt inventories stop the operation rather than resetting ownership.
Removal requires matching server ID, name and subscription. Username must also
match when recorded by readback. A partial-create recovery receipt may omit
username; later recovery bookkeeping preserves a username already recorded.
Replay requires authentication again and omits destructive confirmation.

Sign-in and session reuse follow [tenant authentication](tenant-authentication.md). API-key ownership and mutation behavior remain separate from login.

Offline checks cover utility safeguards supporting T-UI-03 / RHAI-17180 and TA-01 /
RHAI-17179. They do not establish live UI, inference, usage or organization isolation
acceptance. The source contracts reviewed were MaaS `4d71db2` and dashboard
`806ff64d711b15b3f8066464bb3e05f82aca7050`; deployments can differ.
