# Tests

## Install, collect and run

```bash
uv sync --frozen --extra dev --extra ui
uv run --frozen --extra dev --extra ui pytest tests/unit --collect-only -q
uv run --frozen --extra dev --extra ui pytest tests/unit --junitxml=reports/unit.xml
```

Unit tests run offline (they need local Unix-socket access for the session-worker
tests). Add `--import-mode=importlib` to check import isolation and
`--cov=ai_grid_e2e --cov-report=term-missing` to measure coverage. Product suites, their
grouping and fixtures follow the [test execution plan](test-execution-plan.md).

## Unit-test coverage and case traceability


CPA organization lifecycle checks in `unit/test_cpa_organizations.py` verify
provider-only requests, Secret references, private UUID receipts, subscription
guards, directory-independent removal, versioned deletion and exact confirmation. Direct Keycloak and tenant
connections are forbidden by those tests. Subscription checks resolve organization
identity through CPA, retain the approved read-only directory group lookup and
verify removal works without a Keycloak connection. Realm checks cover creation,
retry, protected names, ownership and non-cascading deletion that a linked IdP
blocks. `tests/support/fakes.py` models the shared-realm organization and IdP that
CPA creates (`onboard_organization`) for subscription group discovery. These support
CPA-GIT-13/RHAI-19925 (U-CPA/P0/Partial), not CPA-UI-11 (P0/Partial/OQ-10) or live
LDAP/SSO acceptance.

Provider catalog checks exercise explicit provider/tenant API selection, provider
credentials, aliases/exact IDs, full pagination, native JSON, metadata display,
empty/error responses and sanitized replay. They support U-CPA prerequisites for
CPA-GIT-03/RHAI-19924 and CPA-GIT-11/RHAI-19921 (P0/Auto); offline checks do not
establish provider UI acceptance, live catalog access or tenant isolation.

`unit/` contains offline checks for the Keycloak realm, group, and user utilities. They use an in-memory
HTTP transport and mocked cluster discovery, with no live changes or credentials.
They cover ownership-scoped removal, reuse preservation, retry after partial creation
or deletion, protected realms, and organization-member safeguards. These support-code
checks do not establish passing product cases in the external test plan.
Audit checks cover append/session behavior, resolved interactive replay inputs, private
permissions, parse errors, API/subprocess metadata, and exclusion of credentials/bodies.
User checks run on a realm made by `ag create realm` and cover native group/role
grants, password preservation, account collisions, ownership markers, and confirmed
removal. They do not establish a successful broker login.
Group checks cover creation/reuse, nested definitions, ownership, exact removal
confirmation, and refusal to delete groups with members or children. User checks also
cover directory membership plus MaaS claims, verified-email updates, and preservation
of other required actions. Selection checks cover available definitions without synthetic
defaults, independent yes/no choices without numbering/paging, and separation of group
names from organization-administrator roles. Claims-only flag compatibility is also covered.

Subscription checks cover organization-name/IdP resolution, defined group and model
selection, token-limit validation, provider authentication/discovery, safe reuse,
cross-organization denial, ownership, versioned deletion of the managed catalog pair,
confirmation, and sanitized replay. They support `CPA-GIT-11`/`RHAI-19921` prerequisites
and do not establish `CPA-UI-12`/`RHAI-19922`, GitOps reconciliation, quota, or inference.

Functional/API and UI scenario suites are not currently implemented; their grouping,
fixtures and run order are planned in [the test execution plan](test-execution-plan.md).
Preserve the
existing plan's case IDs and Jira references when adding product tests.

Tenant model utility checks support `T-UI-02` (P0/Auto, U-T-A1 and U-T-B1)/`RHAI-19932`.
They cover direct/portal response contracts, empty/invalid/denied results, readiness
display, exact lookup, session separation, shared sign-in fallback and sanitized audit.
These offline checks do not establish live UI discovery or tenant isolation.


Model deployment checks cover dynamic placement eligibility, multi-cluster payloads,
resource and URI validation, refusal to overwrite existing models, ownership/readback,
interactive selection, preview/apply separation, and sanitized audit replay. These
support `CPA-GIT-03` (U-CPA/P0/Auto)/`RHAI-19924` prerequisites without executing that
case or `CPA-UI-09` (U-CPA/P1/Partial/OQ-9), reconciliation, or live inference.

Undeploy checks cover exact-name consent (terminal and CI), ownership and explicit
unmanaged selection, catalog version locking, concurrent edits, provider dependency
rejection, absent-resource NotFound and `--ignore-not-found`, readback failure, and
replay without consent.
They do not establish live workload/route cleanup or `CPA-UI-10` acceptance.

Current native identity fixtures come from GitOps `nov4` at `1a88249` (upstream main
through `6309914`); the attribute-mapper fixtures check that such brokers are refused.
Checks cover native membership/client-role transport, the organization binding read
by subscription group discovery, role scope restrictions, default user email
verification, plain token/API groups with organization-qualified policy subjects,
additive user reuse and protected cleanup. Company
profiles remain unchanged by native realm creation; user provisioning adds only its
ownership field. These support `CPA-GIT-13` (U-CPA/P0/Partial)/`RHAI-19925` prerequisites.
`CPA-UI-11` (P0/Partial/OQ-10), live rollout, login and inference remain unexecuted.


Shared browser-session checks cover environment/user separation, server-subject pinning,
expiry without unattended login, identity-switch refusal before writes, private
metadata/socket permissions, restricted API forwarding, lease release and actual
worker status/shutdown across processes. They need local Unix sockets, but no desktop,
live credentials or browser download. These support-code checks do not prove a live
IdP login or product acceptance journey passed.


Automatic-login safeguards support `T-UI-01`/`RHAI-19931` (P0/Auto, U-T-A1). They cover
Keycloak password and identity-first forms, credential-entry origin/form checks,
sanitized password-bearing browser errors, IdP hint scoping, input validation,
username/session binding and refusal to borrow another user's cached session.
They do not establish a successful live AI Grid login or customer journey.


Interaction checks cover automated defaults regardless of terminal presence, explicit
`-i`/`--interactive`, acceptance/editing of configured defaults, hidden password input,
manual browser selection and replay without password values or a non-interactive flag.

Tenant subscription inventory checks support TA-01/RHAI-17179 (P0/Partial, U-TA-A)
and T-UI-03/RHAI-17180 (P0/Auto, U-T-A1) prerequisites. They verify direct/portal
contracts, administered versus owner-only scope, model/token-limit display, exact
lookup, empty/error handling, shared configured sessions and sanitized audit replay.
They do not prove live tenant isolation, reconciliation or inference access.

Shared fakes live in `tests/support/fakes.py`; fixture composition lives in
`unit/conftest.py`. Resource-file checks cover YAML/JSON shapes, operation selection, strict inputs,
configuration/consent separation, preview/apply, audit redaction and unchanged
flag-command output without live calls.

`unit/test_framework_boundaries.py` enforces import layering, shared HTTPS policy,
resolved-target reuse, explicit stable storage roots, canonical subscription views,
shared chat validation and read-only credential separation. Local coverage measurement
is optional; pytest-timeout applies a 600-second hang limit. CI integration is deferred;
tests must remain runnable unattended with configuration, secret references and a
headless browser when needed.
