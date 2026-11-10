# Test organization

CPA organization lifecycle checks in `unit/test_cpa_organizations.py` verify
provider-only requests, Secret references, private UUID receipts, subscription
guards, directory-independent removal, versioned deletion and exact confirmation. Direct Keycloak and tenant
connections are forbidden by those tests. Subscription checks resolve organization
identity through CPA, retain the approved read-only directory group lookup and
verify removal works without a Keycloak connection. Historical direct-Keycloak builders live only under `tests/support/`, outside the installed package.

Organization checks cover independent realm/org lifetimes, existing realm/OIDC
reuse, native UUID bindings, ownership receipts, retry after partial writes,
membership/subscription/role guards, non-cascading realm deletion and exact consent.
Historical MockTransport builders prepare old inventory for migration regression
checks; they are never installed or invoked by the CLI. Provider `Tenants`
listing uses cloud credentials only. These support CPA-GIT-13/RHAI-19925
(U-CPA/P0/Partial), not CPA-UI-11 (P0/Partial/OQ-10) or live LDAP/SSO acceptance.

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
User checks cover actual organization-ID resolution, MaaS grant attributes, password
preservation, account collisions, ownership markers, and confirmed removal. They do not
require a portal client named `tenant-demo` and do not establish a successful broker login.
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

Product coverage uses `functional/` and `scenarios/`, grouped by capability as cases
are implemented. `functional/tenant/test_smoke.py` checks the existing utility/API
path; `scenarios/tenant/test_smoke.py` checks portal login, model discovery and key
creation followed by direct inference. Both support T-UI-03/RHAI-17180 (U-T-A1,
P0/Auto), with the UI case limited to smoke steps 1–5. Usage attribution, serving-spoke
proof and full-case acceptance remain separate. See [setup and execution](../docs/tenant-smoke.md).
Shared live fixtures are in `tests/conftest.py`; reusable assertions, page objects and
run ownership are in `src/ai_grid_e2e/testing/`. Live tests require `--run-live`;
missing configured prerequisites produce nonzero setup errors marked BLOCKED.
Preserve the existing plan's case IDs and Jira references in each product test.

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
rejection, absent-resource no-ops, readback failure, and replay without consent.
They do not establish live workload/route cleanup or `CPA-UI-10` acceptance.

Current native identity fixtures come from GitOps `nov4` at `1a88249` (upstream main
through `6309914`); historical attribute fixtures remain for migration conflict checks.
Checks cover native membership/client-role transport, exact broker organization binding,
role scope restrictions, explicit email trust, default user email verification, plain
flat token/API groups with organization-qualified policy subjects, additive user reuse
and protected cleanup. Company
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
`unit/conftest.py`. Run `pytest tests/unit --import-mode=importlib` to check import
isolation. Resource-file checks cover YAML/JSON shapes, operation selection, strict inputs,
configuration/consent separation, preview/apply, audit redaction and unchanged
flag-command output without live calls.

`unit/test_framework_boundaries.py` enforces import layering, shared HTTPS policy,
resolved-target reuse, explicit stable storage roots, canonical subscription views,
shared chat validation and read-only credential separation. Coverage is measured
in Jenkins without a minimum gate; pytest-timeout applies a 600-second hang limit.
See [the review assessment](../review-by-sol.md) for remaining integration gaps.
