# Shared configuration

All utilities use the same environment loader and common option definitions in
`configuration.py`. Command pages link to the option groups they accept; resource
arguments, previews and deletion confirmations remain on their own pages.
Python fixtures use the [CLI-independent environment loader and connection factories](../automation.md)
for provider, Keycloak and tenant access. The factories scope configured protections
to the connection block and restore the previous policy on exit.

## Setup and precedence

```bash
mkdir -p .config
cp examples/environment.example.yaml .config/ai-grid.yaml
chmod 600 .config/ai-grid.yaml
oc config get-contexts
```

The entire `.config/` directory is gitignored. Use kubeconfig-style YAML with named
Grid contexts and existing cluster context names:

```yaml
apiVersion: ai-grid.io/v1alpha1
kind: Config
current-context: local
contexts:
- name: local
  context:
    clusters: [ai-grid-hub, ai-grid-ing-spoke, ai-grid-inf-spoke]
    keycloak:
      url: https://keycloak.apps.example.com
      # namespace: keycloak
      # route: keycloak
      # admin-secret: keycloak-secrets
      # certificate-authority: keycloak-ca.pem
    provider:
      context: ai-grid-hub
      namespace: ai-grid-provider-console
      route: ai-grid-provider-console
      # token-env: AI_GRID_PROVIDER_TOKEN
      # certificate-authority: provider-ca.pem
      # login-origin: https://oauth-openshift.apps.hub.example.com
      # usage-datasource: usage-logs-all   # default for ag get usage --datasource
      # idp-secret-namespace: ai-grid-idp-secrets  # CPA broker Secrets from ag create realm
      # identities:
      #   cpa-admin:
      #     username: grid-admin
      #     password-env: AI_GRID_CPA_PASSWORD
      #     token-env: AI_GRID_CPA_TOKEN
      #     login-idp: htpasswd
      #   unauthorized:
      #     username: no-grid-role
      #     password-env: AI_GRID_UNAUTHORIZED_PASSWORD
      #     token-env: AI_GRID_UNAUTHORIZED_TOKEN
    tenant:
      url: https://maas.apps.example.com
      login-origin: https://keycloak.apps.example.com
      browser: chrome
      identities:
        acme-alice:
          username: alice@acme.corp
          password-env: ACME_ALICE_PASSWORD
          login-idp: acme-corp
      # user-token-env: AI_GRID_USER_TOKEN
      # certificate-authority: tenant-ca.pem
      # discovery-context: ai-grid-ing-spoke
```

The [sanitized template](../../examples/environment.example.yaml) is the starting
point. CLI options override YAML, then each transport uses its documented discovery
and defaults. `--environment FILE` (`-e`) selects the file; `--environment-context NAME`
overrides `current-context`. The default `.config/ai-grid.yaml` may be absent when
connection flags supply the target. A missing alternative file or a context selection
without a file is an error for every utility. A configured Grid context requires at
least one cluster name; tenant and inference calls with explicit URLs do not use its
cluster credentials.

Automation is the default. `-i`/`--interactive` opts into input collection; tenant
login offers configured identity details as defaults. Mutation commands retain their
own preview/apply and confirmation requirements. When a planned change isn't applied,
stderr says so: a preview names the flags that apply it (`--apply`, plus
`--confirm-KIND TARGET` for deletions) or `--interactive`; `--dry-run` and a declined
prompt report that nothing was changed. JSON stdout stays a single object.

## Clusters and provider discovery

The environment file is the boundary of cluster access: `ag` uses only the
kubeconfig contexts its selected Grid lists. `--context`, `--provider-context`,
`provider.context`, `tenant.discovery-context` and `keycloak.cluster` must name a
listed context or cluster; anything else in the kubeconfig is refused before `oc`
runs, and nothing falls back to the kubeconfig's `current-context`. Without an
environment file, commands work only from explicit URLs and token references.
`--cluster` selects an environment cluster name. `--environment-context` selects a
whole Grid. Model `--target-cluster` is deployment placement, separate from the
provider host.

Access to those contexts is prepared outside `ag` (for example `oc login`, a CI
credential or a mounted ServiceAccount kubeconfig). `oc` reads them from
`KUBECONFIG` or `~/.kube/config`; `--kubeconfig FILE` selects one file for every
listed context. `ag` never logs in to a cluster and keeps no cluster credentials.
An optional top-level inventory maps aliases to contexts and pins API servers:

```yaml
clusters:
- name: hub
  cluster:
    kube-context: ai-grid-hub
    role: hub
    server: https://api.hub.example.test:6443
# In contexts[].context, use clusters: [hub] for this inventory alias.
```

Before first use in a run, `ag` checks that the context exists, that its server
matches `server` when set, and that it does not disable TLS verification. Cluster
login settings (`username`, `password`, `token`, `password-env`, `token-env`,
`kubeconfig`, `certificate-authority`) are refused. CA paths elsewhere in the YAML
resolve relative to the file; CLI CA paths resolve from the working directory.

In a container, mount the environment file (with its CA files) and a kubeconfig
holding the listed contexts, set `KUBECONFIG` or pass `--kubeconfig`, and point the
writable state, log and secret directories at volumes.

Provider commands use `provider.context`, an explicit host, or a single configured
hub/sole cluster. Route and namespace default to `ai-grid-provider-console`.
`--provider-context` can select a different provider host from Keycloak when
subscription creation uses `--groups-from-keycloak`. Without that option, hosting
flags select CPA and directory settings are not used. A supplied provider URL must match the discovered Route
when a context is selected. Direct URL access needs a provider token reference.
Authentication uses `AI_GRID_PROVIDER_TOKEN` (or `--provider-token-env`) then the
hosting context's OpenShift token. An explicitly named alternative token variable
must be set. TLS verification is always enabled for provider operations.
Provider CLI connection setup shares the environment/override resolver documented in
[Python provider access](../automation.md#provider-environment-resolution).

### Provider identities

`provider.identities` names provider-console users, for example the cloud provider
admin and a deliberately unauthorized user for access-denial checks. Each entry
holds references only: `token-env` for API calls, `username` with `password-env` for
console sign-in, or both. Optional `login-idp` names the OpenShift login provider
to choose; `login-origin` (per identity, or `provider.login-origin`) is the trusted
origin where browser automation may enter the password. A configured name says
nothing about its permissions; the user defines what each identity is for.

`--provider-identity NAME` authenticates provider API calls with that identity's
`token-env`; `--provider-token-env` still overrides it. A selected identity never
falls back to the hosting context's OpenShift login, so a missing token fails instead
of silently using an administrator credential. Identities without `token-env` are
browser-only and are rejected for API calls. Python fixtures read entries with
[`provider_identity`](../automation.md#provider-identities).

## Tenant gateway and identity

`tenant.url` is the HTTPS MaaS gateway origin without an API path. Tenant commands
can discover it from public HTTPRoutes using `tenant.discovery-context` or
`--discovery-context`; only a unique explicit hostname routing `/maas-api` is used.
Discovery reads routing only; it never sends the cluster credential to tenant APIs.
An explicit URL requires no cluster login.

`--session NAME` selects `tenant.identities.NAME`; omission selects `default`.
Configured username/password references support headless `ag login`. Automatic
login requires a trusted `login-origin`; optional `login-idp` selects the company
broker. Use separate aliases for different users. On `ag login`, explicit credential
flags override the configured identity. Other tenant commands never sign in: they
reuse a session signed in with `ag login`, or an end-user token, and fail otherwise. A partial username/password pair
fails rather than mixing users. `--user-token-env` selects an end-user SSO access
token instead of browser login; it is separate from an inference API key.
See [session behavior](../tenant-authentication.md) and
[headless prerequisites](../headless-authentication.md) for browser installation,
federation, identity pinning and login/logout commands.

Provider and tenant identities never substitute for each other. `--as tenant` is
the default for model/subscription reads; `--as provider` selects CPA. Organization
and usage reads use provider scope. Incompatible identity options are rejected.
See [command identities](../command-identities.md).

`ag query` uses only the configured gateway/CA and `--api-key-file` or `--api-key-env`.
It does not discover clusters, resolve SSO identities, reuse browser sessions or
require the UI extra. `-i` can collect a missing gateway URL only.

## Directory discovery and credentials

Realm commands search the selected Grid's clusters for Keycloak Routes. One match
is automatic; ambiguity requires selection with `-i` or explicit placement flags.
An unreachable cluster makes discovery incomplete; fix access or pin the host.
Optional `keycloak.cluster`, `namespace`, `route`, `deployment` and `admin-secret`
narrow discovery. `--url` accepts a base URL including a deployment path such as
`/auth`, without `/admin` or `/realms/...`. If a host context is also selected, the
URL must match its Route before credentials are read. Preview needs read access.

Realm-administration credentials are selected in this order:

1. `AI_GRID_KEYCLOAK_TOKEN`, or the `--token-env` reference.
2. `--client-id` with `AI_GRID_KEYCLOAK_CLIENT_SECRET`/`--client-secret-env`.
3. `AI_GRID_KEYCLOAK_ADMIN_USER` and `AI_GRID_KEYCLOAK_ADMIN_PASSWORD` (overridable references).
4. The hosting cluster's bootstrap Secret, default `keycloak-secrets`.
5. A masked password prompt (one `*` per character) for interactive direct-URL access.

Service accounts/password grants default to auth realm `master` and need appropriate
administrator permissions. Bootstrap credentials may become stale after password
changes. Directory TLS verification is always enabled. Subscription creation uses
CPA with supplied group names by default. Only --groups-from-keycloak enables
the read-only directory lookup and requires directory configuration/credentials;
removal needs CPA only. User/group lifecycle, inventory and
user-grant/state patches are permanent approved direct Keycloak exceptions for the
reference customer IdP. Production customers bring their own IdP; see
[the identity model](../command-identities.md#customer-idp-and-keycloak-reference-implementation).

Opt-in subscription group discovery (--groups-from-keycloak) never uses administrator password or
bootstrap-secret fallback. With the default token reference it reads
`AI_GRID_DIRECTORY_READ_TOKEN` instead of `AI_GRID_KEYCLOAK_TOKEN`. Alternatively,
select a dedicated `--token-env`, or a service account with `--client-id`,
`--auth-realm` and `--client-secret-env`. Missing read credentials fail before any
admin Secret read. The actual account must have only the required read permissions.

## TLS and private files

Realm creation prepares the reference company broker client and writes its secret
only to the CPA broker Secret on the hub, in `provider.idp-secret-namespace`
(default `ai-grid-idp-secrets`). It saves the non-secret organization IdP config at
`idp/REALM.json` beside the environment file, or `--idp-file`. Realm removal cleans
both, when owned and unchanged, after confirmed remote deletion. See
[realm setup](../create-realm.md#cpa-broker-secret).

Utility-owned HTTPX clients share verified TLS and disabled redirects. They ignore
HTTP proxy environment variables (`trust_env=False`); select an explicit proxy below
when direct access is unavailable. TLS contexts use configured CA files or
Python/OpenSSL default trust, including default CA environment settings.

## Explicit proxy configuration

Configure the selected `contexts[].context` once:

```yaml
network:
  proxy-env: AI_GRID_PROXY
  no-proxy: [localhost, 127.0.0.1, .internal.example.com]
```

Bind `AI_GRID_PROXY` to an HTTP/HTTPS proxy URL through your shell or Jenkins secret
store. Proxy credentials belong in that referenced variable. Alternatively use
`proxy: http://proxy.example.com:8080` for a URL without credentials; do not set both
keys. `no-proxy` accepts a list or comma-separated string of exact hosts, `.domain`
suffixes, or `*` for direct access everywhere. CIDRs, host ports and URL paths are
not supported in bypass entries.

The policy applies to cluster OAuth, provider and Keycloak HTTPX calls, tenant-token
calls, browser-backed tenant calls, and inference. Missing referenced variables or
invalid settings fail before connection. HTTPX still ignores ambient proxy/netrc
settings. `oc` retains its own process environment and kubeconfig proxy behavior;
configure its `HTTPS_PROXY`/`NO_PROXY` separately when needed. Browser CAs still need
browser trust. Proxy selection does not disable TLS checks or enable redirects.

Browser sessions retain only a network fingerprint, not proxy credentials. Changing
the selected proxy/bypass or its referenced value requires logout/relogin or a new
session. Proxy values are excluded from audit/replay and stored browser metadata.

## TLS choices

Verified HTTPS is the default. Configure `certificate-authority` in the appropriate
YAML section or its matching CA flag. Browser login also needs tenant/IdP CAs trusted
by the browser. Explicit `--insecure` is accepted only for tenant/inference test
connections; it skips certificate/hostname checks and is recorded in the audit log.
Routine TLS and browser-session status details stay in the audit log rather than
command output.
This user-approved opt-in also works in unattended runs; it is never an automatic
fallback after certificate errors.
Use consistent TLS settings when reusing a session.

Keep passwords, tokens, API keys and browser data out of Git and reports. Use secret
store/Jenkins environment bindings for referenced variables. Local private locations:

| Location | Purpose |
| --- | --- |
| `.config/` | Ignored environment YAML, local CA files and organization IdP config files (`idp/`) |
| `.logs/` | Sanitized command audit and replay references; see [audit](../audit.md) |
| `.state/` | Ownership and browser-session metadata |
| `.secrets/` | Private API-key files (mode 0600) |

Set absolute `AG_STATE_DIR` and `AG_SECRETS_DIR` to keep inventories and key files in
the same location across working directories. Without overrides, the existing
working-directory defaults remain; there is no automatic receipt migration.
`--state-dir` and `--secret-file` override these roots. Keep all overridden locations
private and outside source control. `AG_BROWSER_SESSION_DIR` takes precedence over
`AG_STATE_DIR/browser-sessions` for browser metadata.

Browser-session metadata defaults to `.state/browser-sessions/`; use
`AG_BROWSER_SESSION_DIR` for isolated jobs. Worker sockets live in a private
`/tmp/ag-browser-UID/` directory. Browser credentials/cookies stay in memory or
private temporary browser data. Audit logs omit tokens, passwords, keys and request
bodies. Replay still requires credentials and fresh destructive confirmation.

## Resource files and diagnostics

Use flags for individual commands or `-f`/`--filename` for a YAML/JSON resource
with apiVersion, kind, metadata and spec. Shared connection/identity settings and
execution/confirmation flags stay outside the document. See
[resource files](../resource-files.md) for kinds, fields and examples.
`--debug` (or `AG_DEBUG=1`) exposes sanitized stack locations for unexpected
failures. `-v` adds safe inference HTTP evidence, and the full plan/result detail of
changes, to stderr.

## Output and exit codes

`-o`/`--output` selects `text` (default: tables, or `KIND/NAME RESULT` for applied
changes), `json`, `yaml` or `name` (`KIND/NAME`). stdout holds only the result;
prompts, previews shown before applying, notices, warnings and errors go to stderr.
`get KIND NAME` returns the single object; an empty list prints `No resources found.`
on stderr and exits 0. Change results carry `kind`, `name`, `result`, `changed` and
`dry_run`. Exit codes: 0 success (including unchanged, preview and empty lists), 1
error (including not found and an invalid command line), 130 interrupted. `remove` and
`undeploy` fail on a missing target unless `--ignore-not-found` is given. `ag query`
always prints the OpenAI-compatible JSON response. See
[output and exit codes](../automation.md#output-and-exit-codes).

Add environment-specific protections in `contexts[].context.protected`:

```yaml
protected:
  realms: [production-company]
  organizations: [production-company]
  clusters: [shared-serving-cluster]
```

These extend built-in protections; they cannot unprotect seeded resources. Name
matching is case insensitive. Subscription group lookup uses a GET-only directory
client. Use a dedicated service account with the read permissions required by the
deployed Keycloak version. The lookup reads shared-realm IdP/client/scope/mapper
configuration and company-realm groups; verify every required GET is authorized.
Do not assume three example roles provide the complete least-privilege policy.
The client blocks writes and disables implicit admin credentials; it cannot reduce
privileges already granted to an explicitly supplied token or service account.

Browser workers close after 30 minutes without a client connection. Idle client
leases expire after 35 seconds; a command that waits longer (for example at an apply
question) reconnects and re-verifies the same signed-in user before its next request. Session inventory reports age and idle seconds.
Use explicit logout in live CI teardown even when a test fails.
