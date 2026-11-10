# Code architecture

This describes the current Python code. Solid arrows show calls or access to an
external system; dotted arrows show configuration or shared support.

```mermaid
flowchart LR
    CLI["ag CLI<br/>flags, -f documents, optional -i"]
    ADAPTER["CLI adapters<br/>selection, prompts, output"]
    RUNNER["Shared mutation runner<br/>preview, confirmation, replay"]
    TEST["pytest<br/>functional tests and scenarios"]
    CONFIG["Environment configuration<br/>contexts, endpoints, credential references"]
    ACCESS["Connection factories<br/>provider, tenant, directory"]

    subgraph LIB["Reusable Python library"]
        PROVIDER["Provider operations<br/>organizations, subscriptions, models<br/>inventory, patches, usage"]
        TENANT["Tenant operations<br/>visible models and subscriptions<br/>API keys"]
        DIRECTORY["Reference IdP operations<br/>realms, users, groups"]
        INFER["Inference<br/>chat and streaming"]
        UI["Playwright page helpers<br/>portal scenario actions"]
    end

    CPA["Cloud provider admin API<br/>provider identity"]
    TA["Tenant API / portal BFF<br/>end-user identity"]
    KC["Keycloak Admin API<br/>separate directory credential"]
    GW["Grid inference gateway<br/>API-key identity"]
    PORTAL["Tenant portal UI"]
    SUPPORT["Shared support<br/>audit, ownership, protections<br/>HTTP/TLS, private files"]

    CLI --> ADAPTER
    ADAPTER --> RUNNER
    ADAPTER --> PROVIDER & TENANT & DIRECTORY & INFER
    RUNNER -->|"apply callbacks"| PROVIDER & TENANT & DIRECTORY
    TEST --> PROVIDER & TENANT & DIRECTORY & INFER & UI
    CONFIG -.-> ACCESS
    ACCESS -.-> ADAPTER & TEST
    PROVIDER --> CPA
    TENANT --> TA
    DIRECTORY --> KC
    INFER --> GW
    UI --> PORTAL
    SUPPORT -.-> ADAPTER & LIB
```

Tests call reusable operations directly. CLI adapters add terminal interaction and
command output; the mutation runner handles lifecycle/patch previews, consent,
execution and replay. API checks and UI actions remain distinct: portal scenarios
use Playwright helpers for the actions being tested.

| Responsibility | Main modules under `src/ai_grid_e2e/` |
| --- | --- |
| Parse and dispatch | `cli.py`, `resource_files.py`, `command_handlers.py` |
| CLI selection and interaction | Resource-specific `*_cli.py`, `cli_support.py` |
| Invocation state and mutation flow | `command_context.py`, `mutations.py` |
| Configuration and connection factories | `environment.py`, `configuration.py`, `provider_access.py`, `tenant_access.py`, `directory_access.py` |
| Provider operations and transport | `organizations.py`, `subscriptions.py`, `models.py`, `provider_resources.py`, `provider_guards.py`, `usage.py`, `provider.py` |
| Resource kind descriptors | `resource_kinds.py`: document fields, provider service, patchable fields, protected names and patch guards per kind |
| Tenant operations and transport | `api_keys.py`, `tenant.py`, `tenant_connection.py` |
| Tenant authentication and session reuse | `browser_login.py`, `browser_sessions.py` |
| Reference customer IdP | `keycloak/company.py` (realm/broker setup, private export and cleanup), `keycloak/users.py` (lifecycle and patch plan/apply), `keycloak/inventory.py`, realm/group helpers, optional `subscription_groups.py` |
| Inference transport | `inference.py` |
| Test composition and assertions | `testing/`, plus fixtures in `tests/conftest.py` |
| Shared safeguards and evidence | `audit.py`, `policy.py`, `ownership.py`, `connections.py`, `network.py`, `private_files.py` |

Provider operations use CPA, and tenant operations use the tenant API. Keycloak
directory management is a permanent reference-IdP exception. Production customers
can bring their own IdP. OpenShift access supports endpoint discovery and provider
authentication; it does not replace product resource APIs. See
[command identities](command-identities.md) for the permitted operations.

## Authentication and inference

```mermaid
flowchart LR
    CONFIG["Selected environment and identity"]
    P["open_provider"]
    T["open_tenant"]
    D["open_directory"]
    PT["Provider token<br/>configured reference or OpenShift context"]
    TOKEN["End-user SSO token"]
    SESSION["Named browser session<br/>isolated by identity, verified before reuse"]
    FRESH["Ephemeral browser context"]
    LOGIN["Shared Playwright login<br/>interactive SSO or configured credentials"]
    IDP["Customer IdP<br/>Keycloak in the reference setup"]
    CLIENT["Authenticated TenantAPI client"]
    KEY["Create API key<br/>one eligible subscription"]
    QUERY["Inference HTTP client<br/>API key, no browser or SSO"]
    GRID["Grid gateway"]

    CONFIG --> P & T & D
    P --> PT
    D -->|"separate credential"| KC["Keycloak Admin API"]
    T --> TOKEN & SESSION & FRESH
    TOKEN --> CLIENT
    SESSION -->|"valid session"| CLIENT
    SESSION -->|"login needed"| LOGIN
    FRESH --> LOGIN
    LOGIN --> IDP
    LOGIN -->|"authenticated context"| CLIENT
    CLIENT --> KEY
    KEY -->|"private secret file"| QUERY
    QUERY --> GRID
```

Browser sessions support tenant authentication; utility resource operations then
use the authenticated API client. UI scenarios separately operate the portal page.
`ag query` needs only its configured gateway, API key and request body. It does not
open a tenant session.

Subscription creation accepts explicit group names in the library and uses CPA
alone. The CLI can collect names manually or, with `--groups-from-keycloak`, use a
separate read-only directory connection to discover and validate choices before
passing them to the library. See [subscriptions](subscriptions.md).

## Execution and local data

Jenkins runs static checks and offline unit tests by default. Its optional live
stages run the tenant API smoke followed by the tenant UI smoke, using real
backends and shared fixtures. JUnit results and coverage are retained. See
[CI setup](../ci/README.md) and [smoke execution](tenant-smoke.md).

Local configuration, audit logs, ownership/session metadata and key secrets live
in the gitignored `.config/`, `.logs/`, `.state/` and `.secrets/` directories.

Ownership has one module, `ownership.py`. A `ReceiptStore` keeps private local
creation receipts for one scope (API keys per gateway and user; organizations per
CPA endpoint). An `OwnershipMarker` writes a random `ag-<kind>:<hex>` token into the
created resource itself: a CPA annotation for models and subscriptions, a Keycloak
attribute for users and groups. `require_owned` is the single `--allow-unmanaged`
policy for removals. Realm inventories keep their own record because they also
distinguish created from reused realms.
Company realm setup also records its broker-secret export in a target-scoped local
receipt. It saves exact bytes to a private file and cleans that unchanged file
after confirmed realm deletion. Kubernetes Secret upload remains an external
administrator setup step; organization operations use CPA's Secret reference.

Receipts require their declared matching fields; incomplete inventories fail
closed. API-key receipts require ID, name and subscription. Username is checked
when readback has supplied it; a recovery receipt saved immediately after creation
may omit it. Later minimal records preserve that readback evidence. Receipt views
are read-only, and a failed file write leaves the in-memory evidence unchanged.

Per-kind rules live in `resource_kinds.py`. The `-f` loader, provider patch planning
and provider catalog reads take document fields, required fields, the provider
service, patchable fields, protected names, name rules and provider-backed patch
guards from one `ResourceKind` descriptor. Adding a kind means adding a descriptor
and its CLI command; a test checks each descriptor against the parser. Descriptor
mappings and their field collections are immutable copies, including patch allowlists.
Connection factories, HTTP configuration and Python examples are documented in
[automation](automation.md).
