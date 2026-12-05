# Automation

Use ordinary command flags or [resource documents with `-f`](resource-files.md).
Every command except `ag query` accepts `-o json`, `-o yaml` and `-o name` for
machine-readable results; see [output and exit codes](#output-and-exit-codes).

## Output and exit codes

Output follows kubectl conventions in every command (the CLI layer only; the Python
library returns the same data as before).

**Streams.** stdout holds only the result. Prompts, a preview shown before applying,
notices such as "Preview only: nothing was changed", `Warning:` lines, progress and
errors go to stderr, so `ag ... -o json | jq` always reads one clean document.

**Formats** (`-o`/`--output`):

| Format | Reads (`get`/`list`) | Changes (`create`, `remove`, `patch`, `deploy`, `undeploy`) |
| --- | --- | --- |
| `text` (default) | Table with uppercase headers, sorted by name. `get KIND NAME` shows one row. | Preview: `KIND/NAME (preview)` and the planned changes. Applied: `KIND/NAME RESULT`, plus essentials such as an API key's secret file. |
| `json` / `yaml` | `list`: an array of the native objects in server order. `get KIND NAME`: the single object, not a one-item array. | One object: `kind`, `name`, `result`, `changed`, `dry_run`, then the operation's own fields. |
| `name` | `KIND/NAME` per line. | `KIND/NAME`. |

`RESULT` is `preview`, `created`, `configured` (an existing resource was repaired
or updated), `unchanged`, `patched`, `deployed`, `removed`, `undeployed`,
`signed-in`, `logged-out` or, with `--ignore-not-found`, `not-found`. `changed` is true only when the applied
operation changed something. Use it for Ansible's `changed_when`. Usage reports
are one object (window, filters and `rows`); text shows the rows as a table, and
`-o name` is refused. `ag query` keeps the OpenAI-compatible JSON response as its
only output (one JSON line per streamed event). `-v`/`--verbose` adds the full
plan/result detail on stderr; `--debug` adds sanitized frames to internal errors.

An empty list prints `No resources found.` on stderr, nothing on stdout (`[]` for
JSON), and succeeds.

**Exit codes.**

| Code | Meaning |
| --- | --- |
| 0 | Success, including an empty list, an unchanged resource, a preview, a dry run, a declined prompt, and a missing target with `--ignore-not-found`. |
| 1 | Any error, as in kubectl: an invalid command line (unknown command or option, missing or conflicting arguments, a `-f` document that does not match the command), not found, authentication, permission, conflict, validation, missing confirmation, partial failure. The message is on stderr. |
| 130 | Interrupted (Ctrl-C or end of input at a prompt). |

**Not found.** `get KIND NAME` for a missing resource exits 1 with
`Error: KIND "NAME" not found.` `remove`/`undeploy` of a missing target also exits
1, even with `--dry-run`, and so does `ag logout` of a missing session (`logout --all`
with no sessions is an empty result). Add `--ignore-not-found` to make a missing target exit 0
with result `not-found` and `changed: false` (nothing on stdout in text mode).

**Idempotency.** Repeating `create`/`deploy` of an identical resource reports
`unchanged` and exits 0; repeating a removal needs `--ignore-not-found`. Changes
need `--apply` (and the exact `--confirm-KIND` value for destructive changes);
without it the command previews and exits 0 without changing anything. `ag login`
and `ag logout` act immediately without `--apply`: they report
`session/NAME signed-in` / `logged-out`, or `unchanged` for a session that was
already signed in or already closed.

Ansible example:

```yaml
- name: Ensure the subscription exists
  ansible.builtin.command: >
    ag create subscription acme-standard --organization acme
    --group research --model opt-125m --token-limit 1000 --window 1m
    --apply -o json
  register: created
  changed_when: (created.stdout | from_json).changed

- name: Ensure the old key is gone
  ansible.builtin.command: >
    ag remove api-key old-key --confirm-api-key KEY_ID
    --apply --ignore-not-found -o json
  register: removed
  changed_when: (removed.stdout | from_json).changed

## CLI execution and Python reuse

CLI adapters capture parsed options in a read-only invocation. Provider, directory
and tenant targets resolve independently and are cached for that invocation;
interactive choices replace option values rather than modifying parser inputs.
The configured persona remains the identity for each scenario/test invocation.

Lifecycle and patch commands share preview, consent, replay and output handling.
`--dry-run` never prompts to apply or performs writes. Without `-i`, applying a
destructive change requires its exact `--confirm-*` flag, even in a terminal.
Interactive destructive changes use one exact-target prompt. JSON output contains
one final object on stdout; any apply preview goes to stderr. Replays omit
confirmation flags and require fresh consent.

Python tests continue to call the reusable operations and access factories below;
they do not construct CLI invocations or use the terminal mutation runner.
Managed and ephemeral browser login share launch/navigation/authentication helpers.
Only the managed worker owns session leases, identity binding and idle lifetime.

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

### Provider identities

Select a configured `provider.identities` entry for API calls with
`ProviderOverrides(identity="unauthorized")`; its `token-env` is used and the hosting
context's own login is never substituted. Browser fixtures read the sign-in
references with `provider_identity`:

```python
from ai_grid_e2e.provider_access import provider_identity

admin = provider_identity(environment, "cpa-admin")
# admin.username, admin.password_env, admin.login_idp, admin.login_origin
```

The result contains references only; read the password from `password_env` at the
point of entry. See [provider identities](cli/configuration.md#provider-identities).

## Subscription group input

The subscription lifecycle library accepts explicit group names and uses CPA alone:

```python
from ai_grid_e2e.subscriptions import SubscriptionOptions, apply_subscription, plan_subscription

with open_provider(environment, ProviderOverrides()) as provider:
    options = SubscriptionOptions(
        "acme-standard",
        "acme-corp",
        groups=["research", "engineering"],
        models=("opt-125m",),
        token_limit=1000,
        window="1m",
    )
    preview = plan_subscription(provider, options).summary()
    result = apply_subscription(provider, options)
```

Groups must match names emitted by the customer IdP. CLI `--group` flags and resource
`spec.groups` use this same path; `-i` can collect names manually. Only the explicit
CLI `--groups-from-keycloak` option discovers definitions and validates claims using
separate read-only directory access. See [subscriptions](subscriptions.md).

## Keycloak environment resolution

Realm utilities and approved GET-only directory discovery can use the same loader
without constructing CLI arguments:

```python
from ai_grid_e2e.directory_access import DirectoryOverrides, open_directory

# Reuse the environment loaded above; discover its Keycloak hosting cluster.
with open_directory(environment, DirectoryOverrides()) as (directory, warnings):
    realm = directory.api("/admin/realms/acme-corp")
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

## Company realm, broker Secret and IdP config from Python

These reusable functions are the realm CLI's implementation:

```python
from pathlib import Path
from ai_grid_e2e.broker_secrets import open_broker_secret, secret_name
from ai_grid_e2e.keycloak.company import (
    apply_company_realm,
    plan_company_realm,
    plan_company_removal,
    remove_company_realm,
)
from ai_grid_e2e.keycloak.realm import RealmOptions

with open_directory(environment, DirectoryOverrides()) as (directory, warnings):
    options = RealmOptions("acme-corp")
    idp_file = Path(".config/idp/acme-corp.json")
    with open_broker_secret(environment, secret_name("acme-corp")) as hub:
        targets = {"broker_secret": hub, "idp_file": idp_file}
        preview = plan_company_realm(directory, options, **targets).summary()
        created = apply_company_realm(directory, options, **targets)
        # After removing the separate CPA organization/IdP connection:
        preview = plan_company_removal(directory, "acme-corp", **targets).summary()
        removed = remove_company_realm(directory, "acme-corp", **targets)
```

`open_broker_secret` connects to the CPA hub (provider context). Without
`broker_secret`, the functions skip the CPA hub Secret.

The client secret is never returned as a value or saved locally. With
`broker_secret`, creation writes the CPA hub Secret and removal deletes it only if
this realm created it and it is unchanged. With `idp_file`, creation saves the
organization IdP config and removal deletes it if unchanged. Removal rechecks
dependencies first and cleans up only after confirmed realm absence. No CPA API
writes occur here. See [realm setup and recovery](create-realm.md). The bare
`keycloak.realm` plan/apply helpers remain available without broker setup.

## Directory inventory and user patches from Python

The reference-IdP library exposes the same operations used by the CLI:

```python
from ai_grid_e2e.keycloak.inventory import get_user, list_groups
from ai_grid_e2e.keycloak.users import UserOptions, apply_user_patch, plan_user_patch

with open_directory(environment, DirectoryOverrides()) as (directory, warnings):
    groups = list_groups(directory, "acme-corp")
    bob = get_user(directory, "acme-corp", "bob")
    plan = plan_user_patch(
        directory,
        UserOptions("acme-corp", "bob"),
        {"groups": ["research"], "roles": ["users"]},
    )
    preview = plan.summary()
    result = apply_user_patch(directory, plan)
```

Inventory functions `list_realms`/`get_realm`, `list_users`/`get_user` and
`list_groups`/`get_group` live in `keycloak.inventory`. Exact reads fail for missing
or ambiguous targets. Lists return projected directory fields; an exact user read
also includes direct groups and broker client roles. Attributes and credentials
are excluded from those results.

`plan_user_patch` validates without writes or prompts and captures a private copy
of the input and directory state in a typed `UserPatchState`. `apply_user_patch` rechecks the deployment,
protections, user, relevant memberships/roles and definitions before applying diffs.
A stale preview is refused. Summaries expose field names without patch values or
private user attributes. Omitted fields and unrelated broker roles are preserved;
empty arrays clear the selected direct grants. Readback verifies affected fields.
Keycloak has no atomic multi-resource lock: concurrent changes during writes or a
later request failure can leave a partial update. Mutations are not retried or
rolled back automatically. These helpers perform no CLI confirmation or replay.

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
redirects and `trust_env=False`. Process proxy variables are ignored consistently;
the selected environment's [explicit network policy](cli/configuration.md#explicit-proxy-configuration)
configures HTTPX and Playwright proxies, with credentials resolved from references.
TLS uses the configured CA or Python/OpenSSL default trust, including its default
CA environment settings. Browser connections use Chromium's independent trust
store and receive the explicit proxy at launch. Tenant/inference callers may explicitly opt out of verification;
provider and directory callers always verify.

## Provider lifecycle and patches from Python

```python
from ai_grid_e2e.organizations import (
    OrganizationOptions,
    apply_organization,
    organization_receipts,
    plan_organization,
)
from ai_grid_e2e.private_files import state_root
from ai_grid_e2e.provider_resources import patch_resource

with open_provider(environment) as provider:
    inventory = organization_receipts(state_root() / "organizations", provider.base)
    options = OrganizationOptions("acme-corp", ("acme.corp",))
    preview = plan_organization(provider, inventory, options)
    # Explicit execution; broker clients/Secrets remain preconfigured prerequisites.
    result = apply_organization(provider, inventory, options)
    patched = patch_resource(
        provider,
        "Tenants",
        result["organization_id"],
        {"spec": {"domains": ["acme.corp", "extra.acme.corp"]}},
    )
```

`apply_organization(..., removing=True, expected_version=VERSION)` rechecks current
dependencies/ownership under the private operation lock. `patch_resource` replans,
checks an optional preview version, uses optimistic backend locking, and verifies
saved fields. Disruptive cluster patches require `confirmed_cluster` even for Python
callers; active-model capacity withdrawal is refused. CLI adapters use these same
functions and keep terminal consent/replay outside the library. `CommandContext`
types their selected environment, resolved targets and original kubeconfig, including
direct adapter callers. Resulting organization names must be valid and unprotected.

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
