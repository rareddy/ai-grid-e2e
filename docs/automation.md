# Automation

Use ordinary command flags or [resource documents with `-f`](resource-files.md).
Use `-o json` where supported for machine-readable results.

## Provider environment resolution

Provider fixtures can resolve an `Environment` and open a client without building
CLI arguments:

```python
from pathlib import Path
from ai_grid_e2e.environment import load_environment
from ai_grid_e2e.provider_access import ProviderOverrides, open_provider

environment = load_environment(Path(".config/ai-grid.yaml"))
with open_provider(environment, ProviderOverrides()) as provider:
    models = provider.items("Models")
```

Explicit `ProviderOverrides` values take precedence over provider configuration;
otherwise a configured provider context/URL, a unique hub or a sole cluster is
selected. `resolve_provider(environment, overrides)` previews those settings
without login or HTTP calls. `open_provider` performs discovery, validates the
Route against an explicit URL, and resolves the appropriate token and CA. It
never prompts or modifies the environment/overrides. Credentials remain
references, not dataclass values. Provider CLI commands use these same routines.

## Keycloak environment resolution

Realm utilities and approved GET-only directory discovery can use the same loader
without constructing CLI arguments:

```python
from ai_grid_e2e.directory_access import DirectoryOverrides, open_directory

# Reuse the environment loaded above; discover its Keycloak hosting cluster.
with open_directory(environment, DirectoryOverrides()) as (directory, warnings):
    realm = directory.api("/admin/realms/qe-company")
```

Overrides select a hosting cluster/context or direct HTTPS URL. Ambiguous discovery
fails without prompting; select a cluster explicitly. `resolve_directory` accepts
an `ExitStack` owned by its caller to retain discovered cluster connections.
`open_directory` owns that stack, checks the Route before reading credentials and
closes temporary connections on exit. Inputs are unchanged. CLI adapters alone add
deployment selection and credential prompts.

`read_only=True` rejects non-GET calls before transport and disables administrator
password/bootstrap-secret fallback. It uses `AI_GRID_DIRECTORY_READ_TOKEN` instead
of the general admin token variable, a custom token reference, or an explicit service
account. Configure limited permissions; an explicitly supplied credential's actual
privileges still depend on the deployment.

Provider and directory resolvers return frozen `ProviderTarget` and `DirectoryTarget`
objects with required resolved fields. Factories accept those targets directly,
without reapplying defaults. A directory target discovered using an `ExitStack`
must be used while that stack remains open. `DirectorySelectionRequired.targets`
reports ambiguous deployments; the CLI catches it to prompt. Python callers can
select an explicit host. The directory factory returns its client and persistence
warnings together; the warnings are part of its result.
These interfaces do not expand the permitted Keycloak utility boundary.

## Tenant environment resolution

```python
from ai_grid_e2e.tenant_access import TenantOverrides, open_tenant, resolve_tenant

selection = TenantOverrides(identity="acme-alice", ephemeral=True)
settings = resolve_tenant(environment, selection)
with open_tenant(environment, selection) as alice:
    models = alice.models()
```

The identity must exist in `tenant.identities`; passwords remain environment-variable
references. Tenant resolution shares CLI precedence, origin validation and optional
public-route discovery. Opening uses the existing shared login/session transport,
never provider credentials. Browser login needs the [headless prerequisites](headless-authentication.md).
No terminal prompts occur. `ephemeral=True` closes the fresh browser on exit;
otherwise the selected identity/session alias reuses a verified managed session.
Library callers can select an identity independently of the ephemeral lifetime.
`resolve_tenant` returns a `TenantTarget` typed mapping, compatible with the existing
session transport. Interactive credential collection and session-management choices
belong to the CLI adapter, not resolver switches.

## Configured protections

`load_environment(path, context_name=None)` and `Environment.load` only parse
configuration. They do not change the active environment policy, so loading several
environments is safe. `open_provider`, `open_directory` and `open_tenant` activate a
snapshot of the selected environment's `protected:` additions for their `with`
block. Existing mutation guards then enforce those names as well as built-in
protections. Closing a block, including after an error, restores the outer policy.
Perform validation and guarded mutations inside the connection block.

Callers assembling clients themselves must explicitly use
`policy.protection_scope(environment.protected)` around guarded operations.
Raw clients intentionally permit negative API probes; these guards are support-code
safety checks, not a replacement for server authorization.

## HTTP, output and local storage

All utility-owned HTTPX clients use `connections.py`: verified TLS, no automatic
redirects and `trust_env=False`. Process proxy variables are ignored consistently.
TLS uses the configured CA or Python/OpenSSL default trust, including its default
CA environment settings. Browser connections use Chromium's independent trust/proxy
configuration. Tenant/inference callers may explicitly opt out of verification;
provider, directory and cluster-login callers always verify.

`TenantAPI.subscription_views()` exposes a consistent typed subscription view for
portal and token connections. `subscriptions()` and `request_raw()` preserve native
resource shapes for existing JSON consumers and protocol assertions. Shared table
formatting lives in `rendering.table`; resource-specific columns remain with their
commands. `inference.build_chat_request` validates convenience requests without
modifying input; `request_raw` remains available for negative probes.

Private file reservation, JSON metadata reads/writes, directories and locks live in
`private_files.py`. Set absolute `AG_STATE_DIR` and `AG_SECRETS_DIR` for automation
that changes working directories. Defaults remain `.state/` and `.secrets/` under
the working directory to preserve existing inventories; no automatic migration is
performed. Explicit `--state-dir`/`--secret-file` take precedence.

## Direct Python clients

Tests can inject an `httpx.Client` into `Provider`, `Keycloak` or `TenantAPI`
without constructing CLI arguments. For example:

```python
import httpx
from ai_grid_e2e.provider import Provider

with httpx.Client(base_url=provider_url, verify=ca_file, timeout=30) as http:
    provider = Provider(http, provider_token)
    response = provider.request_raw("Models", "List", {"offset": 0, "limit": 100})
    assert response.status_code == 200
```

`Provider.request_raw` and `TenantAPI.request_raw` preserve HTTP status, decoded data,
safe headers and timing without raising for HTTP status. `inference.request_raw` is
a context manager yielding the HTTP response for protocol/negative checks. These
interfaces allow server-validation tests without convenience-layer business checks.
Raw response data is sensitive and belongs only in controlled test assertions.
