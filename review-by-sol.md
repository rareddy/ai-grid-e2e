# Response to review-by-opus.md

Updated: 2026-11-09. Scope: utility framework, resource-file input and library resolution.

The later user decision replaces the per-command JSON payload design with resource
documents via `-f`. The review fixes below remain; generic payload options and
result envelopes have been removed.

This response accounts for every finding in [the review](review-by-opus.md).
“Fixed” means implemented in this working tree, not committed or validated live.
Partial adoption and rebuttals below identify the remaining limits explicitly.

## Changes and decisions

| ID | Disposition | Change or reason |
| --- | --- | --- |
| S1 | Rebutted for this task | The large pre-existing untracked tree predates this review response. Committing all of it would mix earlier work with these changes. No automatic bulk commit was made; the lack of history remains a repository concern. |
| A1 | Fixed | Provider, directory and tenant resolution now take an environment and frozen overrides without Namespace construction. CLI adapters retain prompting/replay; smoke fixtures use the neutral loader and tenant resolver. See the section 10 response below. |
| A2 | Naming fixed; category migration incremental | All production imports/raises now use service-neutral `AgError` or a typed subclass. Only the deprecated `keycloak.transport.KeycloakError = AgError` export remains for existing callers. Base validation errors still need incremental category refinement; no claim of exhaustive typed-domain errors. |
| A3 | Fixed for provider/tenant raw requests and inference | Added `ApiResponse`, raw provider/tenant methods and a raw inference response context. HTTP errors retain status, product error code and allowlisted headers. Tenant 404 handling is explicitly optional at call sites. `-v` exposes safe inference status/header/timing diagnostics. Provider monitoring keeps its bounded reader and typed HTTP failures; it does not yet expose a separate raw monitoring interface. |
| A4 | Fixed production boundary; deletion proposal partly declined | Removed combined organization/realm/cascade writers from the installed package. Kept only receipt decoding and live contract readers needed by current operations. Historical builders moved to `tests/support/` for migration fixtures. Realm removal continues to inspect directory dependencies directly: adding a mandatory CPA dependency to directory-only removal would break its separate lifecycle and configured access model. No replacement organization write path was added. |
| A5 | Rebutted replacement; bounds added | The user explicitly requested a live isolated browser per identity reused across commands. Persisted cookie state/profiles introduce secret storage and do not preserve a live authenticated browser. Retained the daemon, added a 30-minute accept-idle lifetime, a 35-second idle client lease/read timeout and age/idle inventory. One client still uses a session at a time; explicit logout remains required for deterministic live CI teardown. |
| A6 | Partial adoption | Added `command_handlers.py` registry and a shared renderer for inventory/patch results. Retained resolved replay builders: replaying original argv can omit interactively resolved targets or retain destructive consent. A generic replay/confirmation rewrite is not needed to support the resource-file interface and could weaken existing safeguards. |
| A7 | Fixed, including library activation | Centralized protected names in `policy.py`, including case-insensitive defaults and seeded tenant patterns. Environment `protected.realms`, `protected.organizations` and `protected.clusters` add protections without removing defaults. Connection factories now activate immutable snapshots for library callers too; see P1 below. |
| A8 | Partial adoption; blanket CLI bypass declined | Raw library calls let tests submit invalid business inputs and inspect the actual server response. Convenience utilities retain validators needed to build coherent plans. No `--validate=false` was added across lifecycle commands: it would conflate server-validation probes with safety/ownership checks and unsupported operation shapes. Use raw clients for negative API tests. |
| A9 | Partial typing adopted | Frozen provider/directory targets, a typed tenant target mapping and typed subscription views now cover the access interfaces. Native CPA resource/patch dictionaries remain open to backend fields; authoritative schema/version handling is still pending. See the complete assessment below. |
| A10 | Rebutted generic paginator | These protocols differ: Keycloak offsets without totals, Connect size/total inventories, membership totals and Loki time/cursor boundaries. One “strictest” loop cannot impose identical completion rules safely. Existing bounded protocol-specific consistency checks remain; no pagination consolidation is claimed. |
| A11 | Partial; general opt-in run ID deferred | Manual onboarding spans separate invocations and later targeted cleanup, so a fresh default run ID per command remains inappropriate. Tenant smoke fixtures now have unique run IDs and exact owned-key inventories. Shared `AG_RUN_ID` propagation across all utilities remains open; general utility teardown is not run-isolated. |
| A12 | Credential fallback fixed; deployed privilege verification pending | Read-only directory discovery uses a separate default read-token reference or explicit token/service-account reference. It rejects administrator-password/bootstrap fallback before reading Secrets. The GET-only facade remains enforced. Actual service-account permissions require deployment provisioning/verification; no claim of server-enforced least privilege is made. |
| B1 | Fixed | Read-specific argument registration removes apply/delete/ownership flags from directory reads. Only cluster patch advertises cluster confirmation; user patch has no deletion confirmation. Parser regression tests cover these distinctions. |
| B2 | Fixed | Organization inventory uses provider-only options and organization positional help. Tenant identity/session options are absent. |
| B3 | Fixed with secret-safe diagnostics | Expected errors have structured categories. Unexpected failures record exception type/module/function and show a neutral message. `--debug`/`AG_DEBUG=1` prints frame locations and exception type; raw exception strings and locals are deliberately omitted because browser/response errors can contain secrets. |
| B4 | Fixed | Cluster read errors classify unauthorized, forbidden, not-found, connection and timeout failures without echoing stderr. YAML failures identify allowlisted missing keys and distinguish type/shape errors without dumping configuration. |
| B5 | Fixed | Cluster guards evaluate the changed cluster's model selectors instead of requiring empty global model/subscription catalogs. Unrelated placements do not block updates. Withdrawal of a deployed placement remains refused; incomplete placement conservatively blocks capacity withdrawal. Hub, last ingress and disruptive-change confirmation remain protected. |
| B6 | Fixed | Shared private locks use O_CREAT, O_RDWR, O_NOFOLLOW and flock without the exists/O_EXCL race. Both API-key and organization locks use them. Concurrent first-use regression passes. |
| B7 | Fixed | Removed the remaining production control-flow assertions as well as the earlier asserts, hoisted sys, and retained unnumbered deployment selection. Missing broker/browser state now produces explicit sanitized errors. |
| B8 | Partial adoption; extra formats/completion declined | The reported inventory/patch commands now honor text/json; help/options are corrected and precedence is documented centrally. Retained standard existing exit statuses and added structured machine error categories for library callers. YAML/name/wide, a complete rendering redesign and shell completion were not added: kubectl-style command organization does not require cloning its entire output/completion surface for this request. |
| T1 | Partial; schemas and live execution pending | Source-pinned fixtures and transport regressions verify support behavior only. Functional/API and UI smoke tests plus opt-in Jenkins stages now exist, but no live pass is claimed. Authoritative versioned CPA/MaaS schemas and configured live credentials remain integration prerequisites. |
| T2 | Fixed | Shared Keycloak/user/provider fakes moved to `tests/support/fakes.py`; fixture composition moved to `tests/unit/conftest.py`. Test modules no longer import one another. The complete suite is checked using importlib mode. |
| T3 | Partial adoption | New response/error tests assert structured fields and inject HTTP transports. Updated affected status assertions instead of relying on HTTP prose. Existing message tests remain where they protect useful user diagnostics; rewriting every prompt/error assertion and dependency seam would add churn unrelated to behavior. |
| T4 | Partial adoption; blanket fixture deletion declined | Unsupported writers are absent from the installed package. Historical MockTransport builders remain test-only to construct old inventories and detect unsafe reuse/migration conflicts. Keeping those fixtures does not authorize production legacy writes. Their simulation-only nature is documented. |
| T5 | Fixed tooling and scoped cleanup; broad logout declined | Added pytest-cov and pytest-timeout to the locked dev dependencies. Jenkins publishes coverage without a gate; each test has a 600-second infrastructure timeout. Fresh smoke contexts close in finally. Global logout is inappropriate for unrelated managed sessions; killed agents still need receipt-based recovery. |
| D1 | Rebutted 80-line README target | The user explicitly asked for a complete beginning-to-end README walkthrough using every utility, with links to individual commands. Preserve that walkthrough and keep common configuration on its shared page. Added one short resource-file entry point rather than duplicating the automation guide. |
| D2 | Fixed | Moved dated investigations to `docs/adr/`, retained small forwarding pages to preserve existing links and adjusted relative references. They are historical source investigations, not current behavioral specifications. |
| D3 | Fixed | Options still derive from argparse. Reviewed descriptions/examples now live in packaged Markdown frontmatter/templates under `reference_templates/`; regenerated pages reflect parser fixes. Added read-option regression coverage. |
| D4 | Partial adoption | Current realm guide and tests documentation explain the production/test-only boundary. Historical contract observations remain in dated research and compatibility-reader documentation where they explain behavior on deployed old inventories; they are not instructions to use removed writers. |
| D5 | Rebutted relocation | The user explicitly requested capturing their decisions in AGENTS.md. Kept the settled decision section there and added the resource-file convention with a pointer to detailed automation guidance. Superseded choices should continue to be replaced rather than duplicated. |

## Current CLI input design

The user's later instruction supersedes the per-command JSON design. Individual
commands use flags. Lifecycle and exact resource reads support kubectl-style
`-f`/`--filename` YAML/JSON documents with `apiVersion`, `kind`, `metadata`, and
`spec`. Patches retain `-p` and `--patch-file`; inference keeps its native request
file. Login/list/usage operations have no document input. Execution consent,
identity and shared configuration stay outside files. Output is the existing
command result, with `-o json` where supported; no wrapper envelope is added.
See [resource files](docs/resource-files.md).

## Validation

- `.venv/bin/pytest tests/unit --import-mode=importlib -q --tb=short`: **724 passed**.
- `.venv/bin/ruff check .` and `.venv/bin/ruff format --check .`: passed.
- `.venv/bin/mypy`: passed, 52 source files.
- `.venv/bin/python -m ai_grid_e2e.cli_reference --check`: passed, zero changes.
- Local Markdown paths checked across 78 files in the preceding review pass.

The counts above describe the preceding review pass. Resource-file redesign checks:

- Full offline unit suite with importlib mode: **742 passed**. The local socket
  worker test required running outside the restricted socket sandbox.
- Ruff lint/format, strict mypy (52 source files) and reference freshness: passed.
- Local Markdown paths verified in 79 files with no broken paths.
- Resource examples parse through the same document/CLI path as actual commands;
  tests cover YAML/JSON/stdin, scope/consent separation, native output, strict field
  types, audit redaction and unchanged browser-free inference.

All tests are offline. No live resources were created, changed or removed for this
review response. External API-schema validation, live contract smoke, run-scoped
scenario ownership and least-privilege credential provisioning remain future work
as identified above.


## Follow-on response to Opus section 9

The snapshot in §9.1 caught the resource-file migration in progress. That migration
is complete: there are no production/test imports of the removed automation
module, no per-command payload/schema options, and the guides/reference use `-f`.
The final validation below supersedes the intermediate snapshot.

| Follow-on item | Action / status |
| --- | --- |
| A2 neutral error naming | Fixed across production; deprecated export only at the old import location. Category refinement remains incremental. |
| A1 environment resolvers | Provider family migrated to explicit environment/overrides plus client factory, with shared CLI behavior. Directory/tenant families remain pending; the narrowed recommendation is accepted. |
| A4 dead realm branch | Removed unreachable `connect_to_grid` CLI default, option collection and summary branch. Removed obsolete onboarding flags from plain-realm replay and added a regression that reparses the generated command. Historical library options remain only for fixture compatibility/rejection checks. |
| A7 example protections | Added commented realm/organization/cluster `protected:` entries to the sanitized environment template. |
| T2 import-mode consistency | Set `--import-mode=importlib` in pyproject's pytest addopts. Plain `pytest tests/unit`, including Jenkins, now uses the same mode. |
| S1 baseline commit | Still the user's call. No bulk commit or unrelated staging performed. |
| A12 service-account privilege | Open deployment prerequisite. GET-only transport remains enforced. No live account provisioned and no claim that admin credentials have become least privilege. |
| A11 opt-in run ID | Accepted for the scenario phase. Existing ownership remains per utility/resource. |
| T1 versioned schema/live smoke | Remains a stated integration gap; no live acceptance claim. |
| B8 extra output formats | Deferred low-priority suggestion; current text/JSON behavior retained. |

Final follow-on validation, after source/template changes were complete:

- `.venv/bin/pytest tests/unit -q --tb=short`: **747 passed** using the configured
  importlib mode, matching the Jenkins command. Local Unix-socket access was enabled
  for the offline browser-worker protocol test.
- Ruff lint/format, strict mypy (53 source files), and generated reference freshness:
  passed.
- Local Markdown paths checked in 79 files; no broken paths.
- Production legacy error-name search finds only the deprecated compatibility export.

No live deployment/account/resource changes were performed. A1 is complete for
provider resolution only; directory/tenant resolution, A12 credential provisioning,
and scenario-phase A11/T1 remain explicitly open.

## Response to Opus section 10 (2026-11-09)

This update supersedes the earlier resolver/scenario status snapshots above.

| Recommendation | Action / remaining limit |
| --- | --- |
| P1 configured protections bypassed by library calls | Fixed. `open_provider`, `open_directory` and the shared tenant connection activate a snapshot of the selected environment's additions for the connection block. Nested/error exits restore the outer policy. Defaults remain protected. Loading configuration stays pure, so inspecting another environment cannot silently switch the current operation's protections. |
| A1 directory and tenant resolvers | Fixed. Added `directory_access` and `tenant_access` with frozen overrides, shared resolution and connection factories. `environment.load_environment(path, context_name)` is the neutral loader; the Namespace loader is a CLI adapter. CLI prompts remain in adapters. The smoke config no longer constructs argparse objects. |
| Rename obsolete automation test module | Renamed to `tests/unit/test_resource_files.py`; it covers the current `-f` design. |
| S1 baseline commit | Still open. No bulk staging/commit of the pre-existing tree; the baseline remains the user's decision. |
| A12 limited directory service account | Still open. The GET-only facade rejects writes before transport, but administrator fallback is retained. No least-privilege account was provisioned during this change. |
| A11 opt-in run ownership | Partially implemented by the tenant smoke's unique run ID, key inventory and recovery receipt. General `AG_RUN_ID` propagation across utilities is deferred; existing manual resource ownership is unchanged. |
| T1 authoritative schemas and live smoke | Smoke implementation and opt-in Jenkins stages now exist. Schema validation and a successful configured live run remain open. Offline support tests and skipped live cases are not acceptance results. |
| T5 live browser cleanup | Fresh smoke contexts close in fixture `finally`; there are no managed smoke sessions requiring broad logout. Abrupt agent termination still requires private-receipt recovery. Additional coverage/pytest-timeout dependencies remain deferred. |

Added 14 offline library-path regressions in `tests/unit/test_library_access.py`.
They load real environment YAML through `Environment.load`, exercise actual realm
and cluster mutation guards before transport, verify immutable/nested policy scope
and error restoration, compare tenant CLI/library identity and session resolution,
and check directory ambiguity, input immutability, endpoint checks before credential
reads, and GET-only enforcement. No live backend is simulated as a passed journey.

The shared [Python automation guide](docs/automation.md) documents the new entry
points and policy lifetime. Authentication, realm and common configuration pages
link to them; the generated command reference was refreshed.

Validation for this follow-up:

- `.venv/bin/pytest tests/unit -q --tb=short`: **777 passed**.
- Ruff lint and format checks: passed (238 files checked for formatting).
- Strict mypy: passed (61 source files).
- Generated CLI reference freshness: passed, zero changes after regeneration.
- Local paths across 79 Markdown files: no broken paths.
- Functional/API and UI smoke files: **2 skipped**, as expected without `--run-live`.

No live resource, credential or deployment changes were made. The checks above
verify support code and documentation, not a successful Grid acceptance run.

## Complete reassessment, including Opus section 11 (2026-11-09)

The [remediation plan](docs/review-remediation.md) records the work sequence. This
assessment supersedes earlier status snapshots. Every finding is listed below;
partial adoption is not a claim that the full recommendation was implemented.

| ID | Current assessment | Implementation / evidence or remaining decision |
| --- | --- | --- |
| S1 | Valid repository concern; not committed | The existing tree is largely untracked. No bulk staging or baseline commit was performed; explanation below. |
| A1 | Implemented; refinements in Q2–Q4 | Environment-based factories and explicit overrides require no Namespace. Provider/directory resolved targets are frozen; smoke uses the tenant resolver. |
| A2 | Implemented hierarchy; partial category migration | `errors.py` provides structured config, validation, HTTP, authentication, transport and contract errors. The deprecated alias is the sole production `KeycloakError` reference. Not every domain guard has a specialized subtype. |
| A3 | Implemented required raw interfaces | Provider/tenant raw responses retain status, safe headers, decoded data and timing; inference raw transport supports negative probes. Optional 404 handling is explicit. |
| A4 | Production writers removed; alternative dependency check declined | Historical combined writers live only in `tests/support`; installed code retains current realm operations and necessary contract/dependency readers. |
| A5 | Hardened daemon retained | Idle/lease bounds and age/idle inventory remain. Replacing live sessions with disk profiles conflicts with the chosen session/security behavior. |
| A6 | Partial implementation | Handler registry, shared CLI support and rendering exist. Resolved replay and resource-specific consent/verification remain explicit. |
| A7 | Implemented | Shared defaults, configured additions and scoped factory activation; library-path guard regressions cover P1. |
| A8 | Alternative adopted | Convenience validators remain; raw transports support invalid-request tests without adding a CLI business-validation bypass. |
| A9 | Partial implementation | Typed access targets and subscription views added. Native provider documents remain open dictionaries pending versioned schema work. |
| A10 | Generic paginator declined | Protocol-specific bounds and consistency checks remain; the reviewer withdrew the generic-loop recommendation. |
| A11 | Current smoke isolation implemented; general switch deferred | Smoke keys have per-run ownership/recovery receipts. General `AG_RUN_ID` propagation is not implemented; rationale and trigger below. |
| A12 | Fallback fixed; deployed permissions unverified | Reader connections reject admin-password/bootstrap fallback and ignore the general admin-token variable. Dedicated read token or explicit service-account/token references are required. Actual account roles remain a deployment prerequisite. |
| B1 | Fixed | Directory reads omit apply/delete/ownership flags; patch flags remain operation-specific. Parser regressions cover this. |
| B2 | Fixed | Organization reads have organization help and provider-only options. |
| B3 | Fixed with deliberate redaction | Debugging exposes sanitized frame locations/type, not secret-bearing exception strings or locals. |
| B4 | Fixed | Cluster failure categories and safe YAML diagnostics identify actionable causes without dumping raw stderr/configuration. |
| B5 | Fixed | Placement-aware cluster checks allow unrelated resources and protect affected models, hub and last ingress. |
| B6 | Fixed | Shared private locks use flock without an exists/O_EXCL race. |
| B7 | Fixed | No production assertions remain; missing browser/broker state raises explicit errors. Selection has no numbering. |
| B8 | Partial; additional surface declined | Existing text/JSON options work and shared precedence is documented. Extra formats, completion and exit-code redesign remain outside this change. |
| T1 | Integration gap remains explicit | Offline fakes are not schema/live evidence. Smoke implementations exist; authoritative deployed-version schemas and a successful credentialed live run are still missing. |
| T2 | Fixed | Shared support fakes, conftest fixtures and configured importlib mode. |
| T3 | Partial implementation | New regressions use structured errors and injected transports. Some prompt/prose and internal-seam tests remain intentionally. |
| T4 | Blanket deletion declined | Test-only historical builders cover unsafe migration/reuse conflicts; no production legacy write path was restored. |
| T5 | Tooling and scoped cleanup implemented | Locked coverage/timeout dependencies; coverage XML in Jenkins without a threshold, 600-second test timeout, fresh-context teardown. Global logout declined. |
| D1 | Fixed size target declined | Preserve the user's required full README walkthrough and link to focused task/common pages. |
| D2 | Fixed | Dated investigations reside under `docs/adr`; forwarding links preserve entry points. |
| D3 | Fixed | Reviewed Markdown templates plus parser-derived options; regenerated reference and freshness checks. |
| D4 | Partial cleanup; history retained where needed | Current instructions use supported commands. Compatibility context remains for retained readers and migration regressions. |
| D5 | Relocation declined | User explicitly requested recording settled decisions in AGENTS.md. |
| P1 | Fixed | Factories scope immutable protection snapshots and restore outer policies after normal/error exits. |
| Q1 | Fixed | All six HTTPX construction/TLS sites now use `connections.py`; route verification and cluster matching are shared. Redirect/proxy policy is explicit and documented. |
| Q2 | Partial; uniform-shape proposal declined | Frozen `ProviderTarget`/`DirectoryTarget` eliminate reader re-defaulting. `TenantTarget` is a typed mapping. Directory persistence warnings remain an explicit result. |
| Q3 | Partial; pure-discovery proposal declined | Access errors use configuration vocabulary with field metadata where actionable. CLI maps fields to flags. Tenant CLI-mode switches and directory prompt callbacks/resolved flag are removed. Discovery retains scoped connections. |
| Q4 | Resolution fix implemented; read-only Namespace proposal declined | CLI retains and reuses typed targets; factories skip resolution of targets. The library no longer carries connected_context/original_kubeconfig. Resolved CLI values remain projected for replay/output. |
| Q5 | Fixed | `cli_support`, `realm_cli`, `directory_cli` and neutral `tenant_connection` remove command-to-root imports. Root CLI is parser/dispatch/main. An AST layering regression enforces library and command import rules. |
| Q6 | Shared tables/views implemented; generic summary proposal declined | Common table renderer serves native inventories, provider catalog, tenant models and subscriptions. Library subscription views normalize portal/API names and retain native responses. Rich mutation summaries remain resource-specific. |
| Q7 | Implemented with compatible defaults | Files/directories/atomic JSON/locks are in `private_files`; explicit state/secret roots are stable across working directories. Existing defaults are retained without silent migration. |
| Q8 | Fixed | `inference.build_chat_request` is shared by CLI and smoke helper, preserves input/extra fields, and leaves raw negative probes available. |
| Q9 | Fixed | Generic oc/Route/HTTPRoute/URL discovery is in `cluster_discovery`; Keycloak-specific bootstrap/startup reads remain in Keycloak, with compatibility re-exports. |
| Q10 | Accepted restraint | Reduced structural duplication; no arbitrary function-length target and no generalized replacement of `OwnedTestKey`. |

### Reasons for partial adoption, disagreement and outstanding work

**S1 — baseline history.** I agree history is needed. A commit covering the entire
pre-existing tree would attest to utilities, tests and documentation written before
this response, not just the reviewed refactor. This checkout has no tracked baseline
for separating those changes. I have not selected an arbitrary grouping or staged
private/unrelated work to make the finding appear closed. A deliberate baseline
commit remains outstanding; this is not a claim that an untracked project is safe.

**A2, A9 and T1 — types versus authoritative contracts.** Typed access targets and
subscription views cover interfaces we own. Server resource dictionaries also carry
unknown/output-only fields that patch/replay and raw tests must preserve. A handwritten
closed resource model would discard data or reproduce the same assumptions as our
fakes. The GitOps checkout is available, but it is not a versioned CPA/MaaS schema
bundle; current research links CPA protobufs and MaaS OpenAPI from separate sources.
There is no verified mapping here from all deployed product images to those artifacts.
I therefore did not vendor an arbitrary `main` snapshot or describe it as authoritative.
Pinning each supported product/schema revision, validating fixtures against it and
running credentialed read-only contract probes remain required integration work.
The existing API/UI smoke is opt-in and has no successful live result in this pass.
Likewise, classifying every remaining generic guard without reviewing its semantics
would create misleading categories; only reviewed errors are specialized.

**A4, T4 and D4 — legacy safety coverage and realm dependencies.** Production combined
organization/realm/cascade writers are removed. Old receipt shapes still occur in
deployed data; test-only builders construct those states so refusal and migration
checks can be exercised. Removing their fixtures would remove safety coverage without
removing a supported write capability. The current realm-only removal deliberately
checks directory IdP/organization dependencies even when CPA is unavailable. Replacing
that with a mandatory CPA lookup would add provider credentials and availability to
an independent Keycloak operation and could miss manually configured directory links.
Those readers and their compatibility explanations remain. Test-only simulated setup
does not establish a supported product workflow or justify new Keycloak utilities.

**A5 — browser persistence.** The user explicitly chose an open, isolated browser per
named identity across commands. Disk profiles would change that behavior, store SSO
cookies at rest and require a profile lifecycle/migration policy. The retained daemon
uses private sockets, subject pinning, request/lease bounds and idle shutdown. This
cost is justified by the chosen live-session behavior. CI smoke uses fresh in-process
contexts and does not depend on the daemon.

**A6 and Q4 — replay and consent are not raw parser serialization.** Replay must
include discovered endpoints, resolved UUIDs, credential references and selectors
while omitting secret values, one-shot consent and temporary kubeconfig paths. A
generic walk of parser actions cannot infer these distinctions. CLI adapters retain
their resolved-value projection for explicit replay and existing manual output, but
connection factories now consume cached typed targets; namespace mutation no longer
causes a second resolution or transport-specific override fields. Resource-specific
confirmation flows also differ: creating a key is non-repeatable, a patch uses version
locks, and deletion requires an exact target. Sharing prompts/rendering is useful;
one universal preview/apply/verify function would need policy switches that hide these
differences rather than simplify them. Existing consent and replay regressions remain.

**A8 and A10 — alternative interfaces.** Raw transport is the supported seam for
negative server-validation tests. Convenience operations retain checks needed to
build valid requests and avoid unsafe mutations; adding `--validate=false` would add
a second CLI path whose bypass scope users could confuse with ownership/consent.
Pagination protocols also differ: Keycloak uses offsets without totals, CPA uses
size/total, membership has its own totals and usage uses time/cursors. Combining them
would require protocol flags or callbacks while retaining all existing consistency
rules. The reviewer accepted both alternatives in the follow-on.

**A11 — run isolation versus a global utility switch.** The implemented smoke creates
one owned resource type, with a unique run name, exact inventory, initial-state
snapshot and recovery receipt; cleanup cannot adopt an unrelated key. General
utilities intentionally retain ownership across separate manual onboarding commands.
An opt-in shared run ID is a reasonable future addition, but implementing it correctly
requires a versioned marker/receipt migration across realm, CPA model/subscription,
organization and per-user key inventories, including uncertain-write recovery and
cross-run refusal. Merely appending an environment value to markers would not provide
those guarantees. I have not made that incompatible ownership change or pretended the
current utilities have run-scoped teardown. Revisit it when a second provisioned
resource enters a scenario, with tests for mixed old/new receipts and concurrent runs.
This part remains accepted but unimplemented, rather than rebutted as unnecessary.

**A12 — local safety versus server privileges.** The previous compatibility fallback
was not sufficient. Read discovery now ignores the general `AI_GRID_KEYCLOAK_TOKEN`
default, uses `AI_GRID_DIRECTORY_READ_TOKEN` or a dedicated explicit reference, and
refuses admin-password/bootstrap fallback before a Secret read. GET-only enforcement
remains. An explicitly supplied credential can still be overprivileged; Python cannot
reduce its server grants. Provisioning and verifying a limited account against the
actual shared-realm/client/scope/mapper and company-group reads remains a deployment
prerequisite. No account or cluster was changed in this refactor.

**B8, D1 and D5 — user-required surface.** Text/JSON behavior and option correctness
are fixed. YAML/name/wide, completion and differentiated process exit codes are useful
additional features, but they would change documented output/pipeline contracts and
are not required to make the current kubectl-style commands work consistently. The
library already exposes structured error categories/statuses. The README remains a
complete linked journey because the user requested it; an 80-line cap would remove
that deliverable. The user also explicitly required settled guidance in AGENTS.md,
so moving it elsewhere would contradict that decision. These are intentional choices,
not unnoticed omissions.

**T3 — useful contract tests versus implementation coupling.** New transport and
configuration tests assert error types/fields, and clients accept injected HTTP
transports. Some exact prompt/error assertions deliberately check user diagnostics;
rewriting those as type assertions would lose that coverage. Refactored internal
patch targets were moved to their owning modules. Replacing every internal seam with
a new public injection parameter would enlarge the library interface for tests
alone. The layering rule and direct library regressions guard reuse without that
additional interface surface.

**T5 — cleanup limits.** Coverage and per-test timeout tooling are now installed and
locked; Jenkins publishes coverage without an arbitrary threshold. A 600-second
timeout bounds infrastructure hangs, not product acceptance latency. Live smoke
contexts close in fixture `finally` blocks and use one-day keys with private recovery
receipts. A global `ag logout --all` would close unrelated work and cannot revoke keys
after an agent is killed, so it is not a substitute for scoped teardown/recovery.

**Q2 and Q6 — preserve information rather than force uniformity.** Resolved
provider/directory fields are typed once. Tenant settings remain a `TenantTarget`
typed mapping because the shared session transport and interactive hidden-password
adapter already consume mappings; introducing a parallel dataclass plus repeated
conversion would add a second representation with no new invariant. Directory
persistence warnings remain an explicit `(client, warnings)` result: placing them on
an unrelated transport object or only in audit would hide useful operation evidence.
Similarly, `TenantAPI.subscription_views()` provides a normalized typed interface
while `subscriptions()` and raw requests preserve native JSON. Changing existing
native output silently would break callers and obscure backend contract differences.
Tables share formatting; mutation summaries retain their domain-specific warning,
dependency and convergence explanations instead of becoming generic field dumps.

**Q3 — pure configuration versus authenticated discovery.** The environment loader
and provider configuration resolver are pure. Directory selection and optional tenant
route discovery intentionally perform bounded read-only inspection. Discovering
Keycloak can require temporary authenticated kubeconfigs; a returned target referencing
one must remain inside its owning stack. Moving all opening into a separate phase
would duplicate selection/default logic or return expired credential paths. The
current directory resolver makes ownership explicit with an `ExitStack`; factories
hide it for ordinary callers. Prompt callbacks and the resolved-mode switch were
removed, selection errors carry candidates, and CLI-only tenant mode switches moved
to the adapter. The remaining credential-loader/route-reader injection seams are
useful for alternate credential sources/offline transport checks, not terminal modes.

**Q7 and Q10 — compatibility and restraint.** Absolute root overrides solve
working-directory changes without moving existing inventories. Automatically deriving
new paths from config location would hide old receipts and make previously owned
resources appear unmanaged; this needs an explicit migration, not a refactor side
effect. Old defaults and explicit flags therefore remain supported. The run receipt
stays specific to the current smoke key; no generic ownership framework was added
only to reduce a line count.

### Final validation for the complete reassessment

- `.venv/bin/pytest tests/unit --cov=ai_grid_e2e --cov-report=term --cov-report=xml:reports/coverage/coverage.xml --junitxml=reports/unit.xml -q --tb=short`:
  **788 passed**, **86% coverage**. The local browser-worker test required permission
  to use its Unix socket outside the sandbox; the complete permitted run passed.
- Ruff lint passed; Ruff formatting checked **245 files**.
- Strict mypy passed for **66 source files**.
- Generated CLI reference freshness passed with **zero changes**.
- Local Markdown checks covered **84 files and 267 heading links**, with no broken
  paths or headings before adding this completion snapshot.
- Functional/API and UI smoke default execution: **2 skipped** without live opt-in.

No live resources, accounts or deployments were changed. These results validate
support code and documentation; live product acceptance, deployed schema matching
and least-privilege account verification remain outstanding as described above.

## Recheck of Opus fourth pass, section 12 (2026-11-09)

This update supersedes the earlier baseline status. Opus verifies the implemented
Q1–Q10 fixes and accepts the documented alternatives. Its new findings R1–R3 are
assessed against the current checkout below.

| ID | Current disposition | Evidence and action |
| --- | --- | --- |
| R1 / S1 | Resolved by existing baseline commit | `3e2d157` tracks the utility source, tests, docs and lockfile. `git status --short` was empty before this review response. No commit was created by this review. |
| R2 | Accepted; deferred maintenance | `provider_cli` still passes cached targets/environment and original kubeconfig through dynamic Namespace attributes. Resolution happens once; the focused tests pass. A typed command context would make the adapter hand-off explicit. |
| R3 | Accepted; compatibility gap remains open | `connections.http_client` disables process proxies for every HTTPX client, and configuration exposes no replacement. An offline comparison confirms the factory constructs no proxy transports even with `HTTPS_PROXY` set. Explicit proxy configuration is the recommended follow-up. |

**R1 — repository state has changed.** The review's warning accurately described
the earlier tree, but the existing baseline now gives subsequent changes a committed
comparison point. This closes the untracked-work concern; it does not establish
live acceptance or retroactively verify every line in the snapshot. Earlier
uncommitted-baseline statements are historical.

**R2 — accept the maintenance recommendation, retain its priority.** The cached
provider target is reused and is not re-resolved. The issue is the untyped adapter
contract, plus unnecessary construction of overrides when a target already exists,
rather than a demonstrated incorrect resource operation. A small typed command
context is appropriate when these adapters are next changed. It must cover direct
adapter callers and tests as well as initialization through `main`, and preserve
resolved replay values and temporary-kubeconfig lifetimes. Rewriting all replay
builders solely for this review would expand a low-priority change without fixing
an observed behavior failure. No adapter refactor is claimed here.

**R3 — agree that documentation alone did not justify the behavior change.** Sharing
the HTTP constructor unintentionally made direct network access a requirement for
previously proxy-capable HTTPX paths. Networks requiring a corporate proxy can fail
even when endpoint discovery succeeds. I recommend an explicit, validated proxy
setting with clear scope and bypass behavior, threaded through the relevant
connection factories while retaining explicit TLS trust, disabled redirects and
secret-safe diagnostics. Browser-backed tenant calls use Playwright's transport,
whereas supplied-token calls use HTTPX; their network settings must be documented
separately. Do not assume Chrome or Playwright follows shell proxy variables.
The review also groups `SSL_CERT_FILE` with proxy settings: the current default
`ssl.create_default_context()` still reads OpenSSL default CA environment settings,
so disabling HTTPX environment processing does not itself disable those defaults.
This distinction does not weaken the proxy finding. No evidence establishes that
every target network is direct-only, so recording that as a user decision would be
incorrect. Proxy support remains unimplemented; this pass reviews rather than
changes network behavior.

Validation for this recheck:

- `.venv/bin/pytest tests/unit/test_framework_boundaries.py tests/unit/test_library_access.py -q --tb=short`:
  **25 passed**.
- An offline HTTPX construction probe with controlled proxy variables confirmed
  zero proxy transports from the shared factory and two from an environment-enabled
  client. It sent no requests and used no real credentials.
- Repository baseline and clean starting state were verified through git.

The earlier 788-test/86%-coverage result remains the last full-suite result; it was
not rerun or relabeled as a new execution in this documentation-only review.

## Independent self-review with Opus fifth pass (2026-11-09)

Reviewed the current source at `9bfc825`, the repository instructions and Opus
sections 12–13. This pass examined authentication, connection configuration,
resource mutation safeguards, local ownership, inference and smoke support. It is
a source review with offline reproductions, not a deployed-product audit. The
working tree was clean at the start. No runtime fixes or live mutations were made.

### Findings, in priority order

**SR1 — High: capacity withdrawal can bypass the active-model guard.**
In [cluster_guard](src/ai_grid_e2e/resource_cli.py:104), a model is affected only
when its placement label selector matched before the patch and stops matching
afterward. Models created by our own `ModelOptions.desired()` select clusters by
`name`. Disabling `ai-grid/enabled`, deleting that label or changing an inference
role can therefore leave the selector matching. `capacity_changed` requests
confirmation but does not add these models to `affected`, so the utility permits
the Update attempt instead of refusing it. This contradicts the documented local
guard and the earlier B5 closure. A backend rejection may provide another layer;
this reproduction does not establish whether a deployed backend accepts it.

Offline reproduction: a model targeting `qe-inf` by its generated `name In`
selector, a cluster labeled `name=qe-inf`, `ai-grid/enabled=true` and
`ai-grid/role=inference`, and an update to `ai-grid/enabled=false`.
`cluster_guard` returned `True` rather than raising. No provider mutation was sent.

Required change: evaluate selector membership together with effective enabled/role
eligibility, and refuse loss of inference capacity for matching models. Preserve
ordinary unrelated metadata updates. Add regressions for disable, label deletion,
inference-role withdrawal, and unrelated models/metadata. Do not treat a typed
confirmation as a substitute for the dependency guard.

**SR2 — High: an audit failure can discard a successful one-time key response.**
[TenantAPI.request_raw](src/ai_grid_e2e/tenant.py:101) records the response event
before decoding/returning the creation result. If that event raises `AuditError`,
the caller never receives the key. There is a second vulnerable event in
[mint](src/ai_grid_e2e/api_keys.py:65), before writing the secret. Either failure can
leave an active server-side key with an empty reserved output file and no ownership
receipt. The secret cannot be retrieved later. The existing documentation warns
about uncertain writes, but inspection cannot recover this one-time value.

Offline reproduction: MockTransport returned HTTP 201 with an ID and dummy key;
the post-response `tenant_request` event raised an injected `AuditError`. Exactly
one POST occurred, the output file contained **zero bytes**, and no inventory file
existed. No actual key was issued.

Required change: retain the already-received successful response and durably store
the one-time secret and minimal ownership receipt before surfacing a post-response
audit failure. Continue refusing subsequent network mutations and never log the
secret. Merely moving `api_key_created` is insufficient because the transport's
response event can fail first. Add separate regressions for both event sites,
including portal-envelope responses and proof that the POST is never retried.

**SR3 — Medium: key ownership files bypass the shared strict reader.**
[KeyInventory.__init__](src/ai_grid_e2e/api_keys.py:25) follows symlinks through
`stat()`/`read_text()` and accepts arbitrary JSON values despite annotating them as
a dictionary. An inventory containing `[]` loads successfully and then raises an
unstructured `AttributeError` during `owned()`. A mode-0600 symlink target is also
accepted. The organization reader has different checks again; Q7 centralized
helpers but did not actually migrate these ownership readers to them.

Both behaviors were reproduced using temporary files and a dummy authenticated
identity. This is a local metadata-integrity/recovery issue, not evidence of a
remote authorization bypass: tenant authorization still applies.

Required change: route ownership reads through `read_private`, validate each
record's shape and ID against its dictionary key, and fail before any mutation on
invalid metadata. Use the common atomic writer while retaining the existing
operation locks and scopes. Cover malformed JSON shapes, malformed records,
symlinks and valid old inventories; do not silently discard corrupt ownership data.

**R3 — Medium: Opus's explicit-proxy gap remains valid.**
[connections.http_client](src/ai_grid_e2e/connections.py:39) still disables process
proxy settings with no configured replacement. Opus section 13 correctly
distinguishes HTTPX, Playwright and `oc`. An explicit selected network policy must
cover cluster OAuth HTTPX, provider/directory APIs, token-based tenant calls,
inference and browser-backed tenant calls. Browser-session reuse must account for
changed network settings; otherwise it can silently keep the old proxy. Keep proxy
credentials out of configuration examples, metadata, replay and logs. Preserve
explicit CA trust, disabled redirects, and the corrected observation that default
OpenSSL CA environment settings still apply. This remains accepted and unfixed;
the earlier offline proxy-construction probe established the behavior.

**SR4 — Medium: some resource operations are still only reusable through CLI state.**
The connection factories are now independent of argparse, but organization
creation/removal still lives inside
[organization_command](src/ai_grid_e2e/organization_cli.py:198), and the provider
patch workflow lives inside
[provider_resource_command](src/ai_grid_e2e/resource_cli.py:131). The reusable
`prepare`/`verify_patch` functions do not execute the guarded, locked operation.
Future tests must therefore construct a Namespace or duplicate lifecycle,
dependency, receipt and readback logic to use these operations. That falls short
of the repository's CLI-plus-Python-helper goal; the existing tenant smoke does
not exercise these provider operations.

Required change: extract typed plan/apply/remove organization functions and a
provider patch function taking an explicit client and operation inputs. Leave
prompts, terminal output, replay and user confirmation in the CLI; preserve the
library's own dependency, protection and optimistic-lock checks. Test direct
Python and CLI parity. Coordinate this with Opus R2's typed command-state cleanup
when touching the adapters, rather than introducing a second refactor afterward.

### Validation and disposition

- `.venv/bin/pytest tests/unit -q --tb=short`: **788 passed in 49.64s**.
- Ruff lint and format passed (**245 files**); strict mypy passed (**66 source
  files**); generated CLI reference check passed with zero changes.
- Focused offline fault-injection/file/guard probes reproduced SR1–SR3. They used
  temporary private files, MockTransport/dummy identities and no live backend.
- These reproductions are not yet committed regression tests, and the runtime
  findings remain open. A passing existing suite does not refute an uncovered
  failure path. No new coverage percentage was measured.

Recommended fix order: **SR1, SR2, SR3, R3, then SR4/R2**. Opus's baseline closure
and its deployment/schema/run-ownership deferrals remain accurate. The earlier
claim that all local safety/framework concerns were closed was too broad: B5 needs
the SR1 regression, Q7 needs ownership-reader migration, and the resource-level
library boundary still has the SR4 gaps.


## Implementation response to self-review and Opus section 14 (2026-11-09)

This section supersedes the open implementation statuses above. The ordered plan
is in [review-remediation](docs/review-remediation.md#active-implementation-pass).
The pre-existing review prose and dated results remain historical. Code changes
are in the working tree; this response does not claim a commit or live deployment.

| Finding | Disposition | Implementation and regression evidence |
| --- | --- | --- |
| SR1 | Fixed | `provider_resources.cluster_guard` checks loss of enabled/inference-role eligibility as well as selector membership. Name-only placement cannot bypass the refusal. Disable, deleted-label and role-loss regressions pass; unrelated metadata remains supported. |
| CP2 | Fixed | `organizations.validate_organization_name` is shared by creation and patching. Both original and resulting names are protected; invalid, seeded and configured-protected targets fail before Update. DNS names may contain valid labels separated by dots, matching the documented name contract. |
| CS1 | Fixed | Typed destructive prompts require explicit `interactive`; attached terminals do not change automated behavior. Exact confirmation flags remain available. Existing realm tests now cover the corrected terminal-without-i outcome. |
| SR2 | Fixed | `audit.preserve_response` defers only post-response audit failures during local recovery storage. `mint` saves the secret and minimal ownership record, then surfaces the original audit failure before readback. Four token/portal/event-site regressions confirm exactly one POST; a request-start failure confirms zero POSTs. |
| CS6 | Fixed | Cleanup records the first sanitized exception type and HTTP status/product code in its private receipt; raw messages/bodies are omitted. Subsequent cleanup failure does not replace the first diagnostic. Receipt/audit persistence errors do not mask the cleanup-required result. |
| SR3 | Fixed | Key and organization ownership use `read_private`/`write_private` with record-shape checks. Symlinks, invalid JSON shapes, mismatched IDs and nonregular files fail closed; FIFO opening is nonblocking before type verification. Existing operation locks and valid receipt layouts remain. |
| R3 | Fixed in code; real proxy validation pending | `network` selects proxy URLs or environment references and explicit bypass hosts/suffixes. All HTTPX factories and Playwright launch paths consume it, including cluster OAuth, smoke and inference. Ambient HTTPX proxies remain ignored. Browser metadata stores only a hash, network changes refuse reuse, and protocol 3 prevents old workers ignoring the policy. Offline transport-selection/launch-setting checks pass; no real corporate proxy was used. |
| SR4 | Fixed | `OrganizationOptions`, `plan_organization`, `apply_organization`, `plan_patch` and `patch_resource` expose guarded operations without Namespace. Operation locks, dependencies, protections, preview versions, backend optimistic locking and readback remain in the library. Direct-Python lifecycle/patch regressions verify reuse and stale/dependency refusal. |
| R2 | Fixed | `CommandContext` types the environment, provider/directory targets and original kubeconfig. CLI initialization and direct adapter calls share the helper. Cached provider targets avoid override rebuilding/resolution; temporary directory kubeconfig lifetime remains with its existing stack. |
| CS2 | Fixed | Gateway prompting goes through `configuration.resolve_gateway`. Explicit or configured discovery context avoids the missing-gateway prompt. |
| CS3 | Fixed | Tenant model/subscription reads, keys and sessions use one replay-argument helper. Credential references, TLS, session, headless/headed and interactive selections retain their existing meanings. |
| CS4 | Fixed shared mechanics; summary sequencing retained | `ask_yes_no` handles all choice loops; `confirm_apply` shares ordinary apply handling. Resource-specific preview/consent sequencing uses the same yes/no primitive. Dispatch checks terminal availability once; credential-specific terminal checks remain where required. |
| CS5 | Fixed | `cli_audit` derives option arity/policy from parser actions. Inline patch values are explicitly omitted at registration; unknown values stay redacted. The neutral audit module accepts a policy callback and does not import the CLI/parser. A traversal regression covers all registered options. |
| CP1 | Resolved by existing user instruction | The user explicitly requested unverified HTTPS and later unattended execution. AGENTS now records that exception for explicit tenant/inference test connections, including automation, while preserving default verification, warning and audit. No new CI-specific prohibition was introduced. |
| CP3 | Accepted existing limitation; optional check declined | Realm removal keeps its Keycloak-only dependency model. The guide now explicitly distinguishes reconciled directory dependencies/local receipts from pending CPA-only organizations. Full rationale below. |

### Intentional choices

**CP1: preserve the requested option.** The earlier user instruction, “actually can
we do like non verified https?”, authorized the opt-in behavior; later requests
required unattended operation. Removing it or banning it solely because Jenkins
is present would contradict those instructions. The generic TLS rule in AGENTS
was stale relative to the session decision. It is now corrected, not used to ask
for the same permission again. Provider, directory and cluster OAuth still verify
TLS; tenant/inference never switch to insecure after a certificate error.

**CP3: no best-effort CPA dependency check.** Adding it would require CPA endpoint,
credentials and availability to influence a realm-only operation. Making failures
only warnings would still leave the same gap and could imply that all pending
organizations had been checked. A reliable cross-system check needs an explicit
CPA-aware onboarding/cleanup contract; it should not appear as an optional side
request hidden inside directory deletion. The guide identifies the reconciliation
window and instructs completion/removal of pending onboarding first. Existing
Keycloak dependency and protected-name checks still run before an ownership
bypass. This accepted risk is not labeled as eliminated.

**CS4: retain domain-specific consent sequencing.** Shared prompts handle the
choice mechanics, but realm/subscription deletion still presents its dependency
plan before typed consent. Model deployment and key creation keep their own
summary/output timing. Collapsing that sequencing into one generic summary function
would hide useful resource details and is unnecessary to make choices consistent.

**R3: explicit settings, separate process paths.** Environment configuration uses
`network: {proxy-env: NAME, no-proxy: [...]}` or a credential-free `proxy` URL.
HTTPX and Playwright receive the selected policy; `oc` retains its existing process
and kubeconfig proxy handling. Bypass entries support exact hostnames, domain
suffixes and `*`; CIDR/port/path forms are rejected rather than silently interpreted
differently by HTTPX and Chromium. Explicit bypass-all selects Chromium's direct
transport. Proxy credentials travel only in private process/IPC memory, not saved
browser metadata, audit or replay. The default CA environment behavior remains as
corrected in Opus section 13. Real proxy/backend validation remains an integration
check, not an offline pass claim.

### Final validation of the implementation response

The full offline suite passed: **821 tests**, **86% coverage**, in 55.18 seconds.
Ruff lint, Ruff formatting (251 files), strict mypy (71 source files), generated
CLI-reference freshness, local Markdown paths/heading links and `git diff --check`
passed. The default functional/API and UI smoke selection reported **2 skipped**
without live opt-in. No live resources were changed; live backend acceptance,
real proxy verification, authoritative schema checks and directory-account
permission verification remain unclaimed.

## Architecture response to Opus sections 15–16 (2026-11-09)

The latest review proposes architecture changes rather than new product utilities.
I accepted AR2, AR1 and AR3, in that order. Their interface choices were recorded
before implementation in [the plan](docs/review-remediation.md#architecture-follow-up-opus-sections-1516).
This response supersedes earlier implementation descriptions where applicable;
the reviewer’s findings remain intact. Changes are in the working tree.

| Finding | Disposition | Result and verification |
| --- | --- | --- |
| AR2 | Implemented | `Invocation` snapshots parser selections without rewriting them. Interactive resource choices produce replacement values; typed invocation state holds separately resolved provider, directory and tenant targets, original kubeconfig and command diagnostics. Configuration and targets are cached for the invocation. Subscription setup no longer clears/restores hosting fields. Shared connection replay reads resolved targets. Tests exercise both resolution orders, snapshot immutability, independent identity replacements and single tenant resolution. |
| AR1 | Implemented | `mutations.run_mutation` owns preview placement, dry-run/apply choice, audited exact-target consent, execution replay and final output. Realm/user/group lifecycle, subscription, model lifecycle, organization, API-key, provider patch and directory patch adapters use it. Organization deletion now audits missing, wrong and accepted consent; API-key revocation and disruptive cluster patches use the same consent implementation. Mutation replay happens after consent, rather than in dispatch. Runner tests cover no prompts/writes on dry-run, terminal-without-i refusal, one JSON stdout object and audit-failure refusal. Existing transport tests cover resource-specific safeguards. |
| AR3 | Implemented | `browser_login` owns optional runtime loading, browser/context launch, navigation, automatic/manual sign-in, authenticated completion and sanitized errors. Ephemeral connections and `BrowserOwner` use those same functions. Partial launch closes acquired resources without leaking browser errors. `TenantTarget` moved to a neutral module and stays typed into `user_connection`. Browser login no longer imports the tenant connection module; the daemon no longer imports tenant connection helpers. The worker still owns leases, subject binding and lifetime. Existing and new browser fakes exercise these seams; the real socket-worker protocol test also passes. |
| AR4 | Deferred | CP2 is already fixed directly in shared organization validation/protection, with regressions. A single descriptor spanning parser syntax, product fields, provider services, identity exceptions and domain policy would be a second substantial redesign. The current kinds are stable; this pass adds none. First design that descriptor around the next supported product kind and demonstrate that its distinct rules fit, then migrate existing kinds. Removing tables now without that contract risks replacing visible duplication with implicit cross-layer coupling. This is an accepted exploration, not a claim that the nine representations are unified. |
| AR5 | Deferred with A11 | The review explicitly conditions this work on A11 and a second scenario-provisioned resource. Existing local receipts and backend markers encode different ownership scopes and deletion guarantees; combining them needs versioned migration and backward compatibility. This pass provisions no new scenario resource. Renaming their modules without that migration would not produce the proposed ownership interface. Current strict private files, scoped inventories and protected-resource checks remain in place. |
| AR6 | Accepted follow-up; prior deferral superseded | The user explicitly approved direct Keycloak user/group management because no product API supports it. The boundary objection no longer applies. Extracting user-patch domain logic into reusable plan/apply library operations remains applicable future implementation work; this policy/documentation update does not claim that extraction is complete. |
| CP2 | Existing fix retained | Both current and resulting organization names pass shared protection/validation before provider Update. Existing rename/protected-name regression cases remain part of the suite. |
| MU1–MU5 | Withdrawn/rejected proposals remain excluded | Configuration still chooses the persona; one test acts as one persona. No per-test persona override framework, extra persona session cache or per-user secret-path redesign was introduced. |

### Interface and compatibility choices

The parser still returns `argparse.Namespace`. CLI entry adapters convert it to an
`Invocation`; converting an existing invocation returns the same value. Inheriting
Namespace preserves the adapters’ existing argument-acceptance surface, while the
frozen snapshot rejects field writes and copies list selections. Typed cached
resolution state is intentionally mutable during connection discovery: discovered
URLs and temporary kubeconfigs become available only then. It is separate from the
original selections. Connection or identity replacements invalidate the relevant
cache; resource-only replacements retain it. No original Namespace is modified.

Resource summaries keep their existing native shapes. The runner takes the
adapter's renderer rather than inventing a common product-result envelope. Domain
plans, ownership checks, dependency checks, optimistic locking and post-write
verification remain in their library operations. This retains direct Python test
reuse and keeps terminal policy out of product operations. Ordinary interactive
changes use yes/no; destructive changes use one exact-target prompt, rather than
an extra yes/no prompt followed by a second confirmation. `--dry-run` always wins.
All exact-target attempts use the `deletion_confirmation` audit event, including
disruptive cluster patches; replay omits all confirmation flags.

`tenant_auth` is now documented as a CLI selection/prompt adapter. Its existing
connection-helper imports remain compatibility exports for callers; they contain
no alternate implementation. Tests patch browser sign-in/runtime seams in
`browser_login`, rather than relying on function-local cross-imports. The remaining
lazy import from tenant transport to the worker is intentional optional transport
selection; the worker has no reverse import into that transport.

No CLI commands, product endpoint choices, credential grants or dependencies were
added. No live backend or browser acceptance run is claimed. Existing external
schema, directory-account and real proxy validation prerequisites remain open.

### Architecture-pass validation

- **848 offline unit tests passed**, with **87% coverage**, in 55.89 seconds.
  The shared mutation runner has 100% statement coverage; this is an offline
  support-code result, not product acceptance.
- Ruff lint and formatting (254 files), strict mypy (73 source files), generated
  command-reference freshness and `git diff --check` passed.
- Local Markdown checks passed for 82 files and 284 heading links. An AST check
  found no remaining assignments to parsed `args` fields in CLI modules.
- The two live smoke cases skipped without live opt-in. The offline suite ran
  outside the sandbox because it blocks the worker's local Unix socket.
  No live resource mutations, real browser login or backend acceptance run occurred.


## User decision: Keycloak directory exceptions (2026-11-09)

The user confirmed that no product API supports user/group management and asked to
add it to the exception list. Approved direct Keycloak operations now include realm
lifecycle/inventory; user and group lifecycle/inventory; user enabled-state,
membership and broker-role patches; and the existing read-only subscription group
discovery. AGENTS, command identities and generated command references reflect this
scope. Organization identity/lifecycle and subscription writes remain CPA-only.

This supersedes the historical AR6 boundary rationale, including Opus section 17's
agreement with it. AR6 is accepted follow-up work; its implementation is not part of
this documentation-only change. No unrelated Keycloak operations are authorized.


### Clarification: permanent reference-IdP support

The user clarified that production customers bring their own IdP and Keycloak is
this framework’s reference implementation. Keycloak directory utilities are
permanent supported capabilities, not temporary product-API substitutes. Their
continued maintenance and reusable library extraction must be evaluated on that
basis; waiting for a Grid customer-directory API is not a valid deferral reason.
External IdP onboarding stays with CPA's supported identity-provider contract;
Keycloak-specific administration/group discovery/password-form helpers do not
imply equivalent support for every customer IdP. The standing guidance, walkthrough
and command references now record this model.

## Recheck of Opus sections 17–18 (2026-11-09)

Section 18 correctly reopens **AR6** after the permanent reference-IdP decision.
The previous response accepted that work but did not implement it. This pass
implements it, along with I1 and V1. Section 17's verification of the earlier
safety fixes remains applicable; this pass does not reopen the withdrawn MU
proposals or add another customer-IdP login adapter.

| Finding | Disposition | Current result |
| --- | --- | --- |
| AR6 | Implemented | `keycloak.users.UserPatchPlan`, `plan_user_patch(kc, options, patch)` and `apply_user_patch(kc, plan)` now own validation, protected-target checks, preview snapshots, diffs and readback. `keycloak.inventory` owns projected list/get functions for realms, users and groups. `directory_cli` only selects inputs/connections, parses JSON, invokes the mutation runner and renders results. |
| I1 | Implemented | Directory lifecycle replay moved to `realm_cli`; subscription replay moved to `subscription_cli`. Directory configuration field-to-flag hints moved to `directory_cli`. Shared `cli_support` imports no Keycloak types or subscription options. The existing AST import-layer test now restricts Keycloak imports to the directory library/adapters, group picker and explicit subscription-discovery adapter. |
| V1 | Implemented | Removed `cli_support.confirm_removal` and its root/realm compatibility exports. Its noninteractive-terminal regression now exercises the actual `mutations.confirm_target` implementation. There is one destructive-consent implementation. |
| V2 | Opportunistic recommendation adopted; compatibility retained | Connection replay reads explicitly from typed resolved targets and original options, without `Invocation.__getattr__`. Touched realm/subscription summaries explicitly choose the resolved host. Directory override translation reads original options, and user-patch setup reads the resolved directory's shared realm. Other existing adapters retain the compatibility fallthrough; its eventual removal remains a migration, not a known runtime defect. |
| V3 | Watch; no redesign needed | No new mutation-runner parameter was added. User patching uses its existing plan/apply callbacks. A policy object remains appropriate if future callers require additional switches; introducing one now would only change call syntax. |
| V4 / CP1 | Additional confirmation request not adopted | Existing session instructions explicitly authorized optional unverified tenant HTTPS and unattended operation. That authorization remains in effect; another confirmation would repeat the settled choice. No TLS rule or default was relaxed in this pass. Explicit tenant/inference opt-out remains documented/audited; provider, directory and cluster login continue verifying TLS. |
| V5 | Process recommendation deferred | This recheck does not stage or commit the accumulated working tree. It contains earlier implementation changes and user/Opus review edits; treating all of it as a new approved commit or attempting to reconstruct historical slices would mix ownership and obscure the actual review scope. The changes remain reviewable in the working tree. This is a process item, not an implementation fix or a clean-tree claim. |
| I2 | No action, agreed | Keycloak remains the only automatic password-form adapter. Generic manual SSO and login-origin checks remain. A second unattended customer-IdP integration would justify a real adapter seam; none was requested here. |
| I3 | No action, agreed | Organization onboarding already supports issuer/IdP configuration through CPA, independently of a local realm. This pass adds no Keycloak organization writes. |
| AR4 / AR5 / A11 | Prior agreed deferrals retained | A per-kind descriptor awaits the next product kind; unified ownership/run identity awaits its migration contract and another scenario resource. The prior architecture response explains those tradeoffs. The permanent Keycloak adapter now makes the eventual ownership seam concrete, but does not remove the need for compatible receipt migration. |
| A12 | Code requirement retained; optional deployment prerequisite | Limited server-side directory-reader permission verification remains necessary only for users of `--groups-from-keycloak`. Default subscription creation and the lifecycle library continue using supplied group names and CPA alone. Offline tests do not provision or prove those actual permissions. |

### User-patch interface and safeguards

The plan copies the supplied patch and directory state; changing the original
input after planning cannot change its selected grants. Its summary contains only
the realm, username, field names and preview status. Its representation excludes
private user attributes and patch values. Applying to another Keycloak deployment
is refused before requests.

Apply replans through the same validation path, checks protections again and
compares the previewed user, relevant direct memberships/roles and definitions
before writing. This also closes a weakness in the previous CLI-only implementation:
that implementation planned afresh after consent, so a change while the user
reviewed the preview could be silently accepted. The CLI now passes the original
plan into apply; both direct Python and interactive-CLI stale-preview refusals
are covered.

Group arrays replace direct memberships; role arrays replace only the
`saas-broker` client's `users`/`admins` mappings. Unrelated roles, omitted fields,
credentials and attributes remain untouched. Empty arrays remove the selected
grants. Readback must match before reporting saved. No automatic mutation retry
or rollback was added. Keycloak still has no atomic multi-resource version lock:
a change during writes or later HTTP failure can leave partial state. The docs
retain that limitation rather than claiming transaction safety or token revocation.

Directory inventory functions return projected fields instead of exposing native
attributes/credentials. Exact user reads additionally retrieve direct groups and
broker client roles without modifying the source representation. Lists paginate
through the existing transport. Exact missing/ambiguous matches fail closed.
The CLI preserves its existing output shapes and uses these same functions.

### Verification scope

New checks use the existing Keycloak HTTP fake and exercise the public library
interface, rather than patching `directory_cli.find_user` or other CLI internals.
They cover direct plan/apply, input snapshot isolation, no-op reuse, clearing grants,
protected targets, stale user/grants/definitions, mismatched deployments, readback
failure, single-attempt partial failure, projected/paginated inventory, CLI parity
and an interactive preview race. The import-layer test enforces the IdP dependency
rule. A replay regression disables attribute fallthrough and still resolves the
correct independent directory/provider targets.

Documentation now describes Python directory inventory and patch operations,
updates the architecture module map and patch-user command reference, and corrects
the user-removal example to explicitly opt into its interactive prompt. No new CLI
verb, dependency, identity-selection framework, product endpoint or live mutation
was introduced. Authoritative API schemas, real proxy verification, actual reader
permissions and real API/UI acceptance remain external validation prerequisites.

### Validation of this recheck

- Full offline suite: **892 passed**, **88% coverage**, in 61.04 seconds.
- Ruff lint and formatting passed (**258 files**); strict mypy passed (**75 source files**).
- Generated command-reference freshness and `git diff --check` passed.
- Local documentation checks passed: 837 file links and 297 heading links across
  83 files. Both live smoke tests skipped without `--run-live`.
- No live backend, real browser sign-in, proxy or directory-reader permission test was run.
  These results establish support-code behavior only.

## Independent verification of Opus section 20 (2026-11-09)

Reviewed `git diff 2e31649...38418b2` (31 files), Opus sections 19–20, the
current repository rules and the relevant plan prerequisites (CPA-GIT-11,
CPA-GIT-13, TA-01 and T-UI-03 with their published Jira mappings). Opus's changes
are committed in `38418b2`; section 20's original uncommitted description is now
historical. This response's fixes remain in the working tree.

### Standards

The independent standards review found two ownership-boundary issues and one
policy-encapsulation concern. All are fixed:

| Finding | Evidence and correction |
| --- | --- |
| Incomplete receipts could authorize removal | `owned()` skipped declared fields absent from the receipt. Loading and recording now require every mandatory matching field; ownership also explicitly checks their presence. API keys require ID, name and subscription. |
| Read-only receipts exposed mutable inner records | The outer proxy still permitted edits to each stored dictionary. Each returned record now has its own read-only proxy. |
| Frozen descriptors exposed mutable policy dictionaries (judgment) | A caller could change global patch allowlists and required-field rules. `ResourceKind` now copies and freezes mappings and their collections at construction, including inputs supplied by library callers. |

Standards: two documented-rule findings, worst incomplete ownership evidence;
one heuristic finding, mutable resource policy. No API-boundary regression found.

### Spec

The independent behavior review confirmed that the receipt matching violated
section 20.1's requirement that matching fields agree, and that descriptor mappings
did not fulfill section 20.2's frozen-policy intent. Those fixes are described above.
It also found two existing gaps along the changed paths:

| Finding | Correction |
| --- | --- |
| `-f --groups-from-keycloak` contradicted the resource-file guide | Classified directory discovery as an execution switch, separate from document fields. Regression coverage verifies explicit discovery with manifest groups and no discovery when omitted. |
| Organization removal by name bypassed protection of its UUID | Lifecycle planning now checks the resolved UUID as well as the supplied identifier and resolved name. Both ordinary and unmanaged-removal paths refuse a protected UUID before writes. |

Spec: four findings, worst incomplete ownership evidence. The manifest and
organization issues predate Opus's refactor; fixing them restores documented
behavior without expanding the supported API boundary.

### Additional fixes and review dispositions

| Item | Disposition and rationale |
| --- | --- |
| Partial-create API-key recovery | Preserved deliberately. Username is unavailable immediately after POST, so it is an explicit optional matching field, checked whenever recorded. ID/name/subscription remain mandatory. A later minimal smoke-recovery record merges with existing allowlisted metadata instead of discarding the recorded username. Existing post-response audit-failure tests still exercise secret/receipt preservation before any readback or retry. |
| Local receipt write failures | `record()` and `discard()` construct the next inventory and persist it before replacing in-memory evidence. Failed persistence no longer leaves the live object claiming ownership that was not saved, or forgetting a receipt still on disk. |
| Malformed marker containers | Annotation/attribute reads treat malformed containers as unowned. Stamping refuses them with sanitized `AgError` messages and preserves the input. This prevents uncaught attribute errors without silently overwriting server fields. |
| Subscription deletion version | Python booleans passed `isinstance(version, int)`. Removal now requires an actual positive integer, consistent with organization/model deletion; invalid versions are refused before DELETE even with unmanaged permission. |
| V6 | Adopted. `UserPatchPlan.state` is a frozen `UserPatchState` with typed fields. Deep-copy snapshots, stale-preview equality checks, and private representations are preserved. This does not claim deep immutability of raw directory JSON or atomic Keycloak updates. |
| L1 | Deferred, not a required migration. The user's no-existing-resources decision removes any need to migrate old marker/receipt formats, but does not make the test fixture dependency disappear. Current `test_directory_library.py` provisions its current user/group/patch tests through `apply_legacy_realm`; the same fixture machinery supports realm and identity-contract checks. Deleting `tests/support/legacy_*.py` wholesale would discard or break current behavior coverage. Replace those provisioning fixtures with current-contract setup first, then delete the obsolete receipt reader and its conservative realm-dependency checks together with tests that are truly legacy-only. Retaining a refusal-only dependency check is safe meanwhile; it neither writes legacy state nor grants deletion authority. No legacy production writer or compatibility migration has been introduced. |
| A11 | Remains deferred. A shared creation receipt does not replace the scenario-specific run intent, nonce, preexisting IDs or failure evidence in `run.json`. |
| V2 / V3 | Retain the previously agreed opportunistic fallthrough migration and mutation-runner watch. This review found no new correctness defect requiring those redesigns. |
| A12 / CP3 | Retain explicit limited-directory-reader prerequisites and the documented Keycloak-only realm-dependency limitation. Offline verification does not establish real permissions or reconciliation safety. |

Verified each section 20 adoption: API-key and organization receipt factories and
locking; model/subscription annotations; group/user attributes and creation
readback; realm inventory refusal; document fields/verbs/required fields; provider
catalog exact-name lookup; provider patch allowlists, separate-field rules,
protected/invalid renames, placement guards and cluster guards; parser resource
defaults and audit/replay behavior. The specialized realm inventory remains
separate as intended. No rollback, automatic mutation retry, direct product-store
write, additional IdP adapter or live mutation was added.

Updated the architecture, automation, API-key and organization guides, and the
reviewed templates/generated references for subscription creation and key,
organization and subscription removal.

### Validation of section 20 verification

- Full offline unit suite: **944 passed**, **88% coverage**, in 64.12 seconds.
  JUnit and coverage XML were written to the ignored reports directory.
- Ruff lint and repository formatting checks passed (**263 files**); strict mypy
  passed (**78 source files**).
- Generated CLI-reference freshness, its local-link/example regression checks,
  and `git diff --check` passed.
- Both deployed smoke tests skipped without `--run-live`. No live login, product
  mutation, real proxy test or directory-reader permission check was performed.
  These results verify support code, not deployed customer-scenario acceptance.

## Response to Opus section 22 (2026-11-13)

Scope: the review of `3153098` (seven `ag` to-do items). Fixes are uncommitted on
`main`, on top of `3153098`. Each finding was checked against the code and, where
it names CPA behaviour, against `ai-grid-provider-backend` at `cd03b7f`.

### Fixed

| Finding | Change |
| --- | --- |
| FP1 (whole merged IdP checked against the create allowlist) | Not a defect against the current contract: Connect JSON emits only `IdentityProvider`/`OidcConfig` proto fields, all on the allowlist. Hardened anyway: the patch path now checks only the keys the patch supplies (`identity_providers.check_keys(patched)`), then checks the merged IdP for required OIDC fields and HTTPS endpoints. A field CPA adds later is sent back as read. Test: `test_identity_provider_patch_keeps_stored_fields_as_read`. |
| FP2 (defaults filled into unpatched fields) | Fixed. Defaults (`title`, `enabled`, `defaultScopes`, `validateSignature`) are applied only when the patch adds an IdP to an organization without one, which matches what CPA stores on write and keeps readback verification exact. A changed IdP is sent as merged. Tests: `..._keeps_stored_fields_as_read`, `..._can_be_added_with_cpa_defaults`. |
| FS5 guard side effect and local imports | Fixed. IdP validation moved to a new `identity_providers.py` with no `resource_kinds` dependency, which removes the cycle and the function-local imports; `organizations.identity_provider` is re-exported. `organization_patch_guard` only validates now. Adding defaults is a separate, explicit descriptor hook, `ResourceKind.normalize` (`organization_patch_normalize`), which runs after the guard. |
| FS1 (IdP change non-disruptive) | Partly adopted. `disruptive` means "confirm the exact cluster" (`Confirmation("cluster", …)`, `--confirm-cluster`), so marking an organization patch disruptive would ask for a cluster name. Patches already need a preview and an explicit `--apply`. A new descriptor field, `ResourceKind.impact`, adds a `warnings` entry to the preview whenever `spec.identityProvider` is patched: "Changes how every member of the organization signs in…". Whether to also require `--confirm-organization` for IdP patches is left to the user. |
| FS2 (datasource default resolved in the CLI) | Fixed. `Usage.discover(provider, requested, *, environment=None)` applies the order: explicit name, then `provider.usage-datasource`, then the only datasource. The CLI passes the environment through, and pytest callers get the same default. Documented in `docs/usage.md`. |
| FS3 (observed CPA behaviour stated as fact) | Fixed. `docs/resource-utilities.md`, the `patch organization` reference and `docs/provider-inventory.md` now cite the backend proto at `cd03b7f` and say these behaviours have not been exercised live by this utility. |
| FS5 duplicated realm-name list | Fixed: `realm_not_found(name, realms)` builds the list once. |
| FS5 catch-all test file | Fixed. `tests/unit/test_cli_followups.py` was removed and its tests moved to the modules for their areas: `test_directory_library.py` (realms), `test_resource_kinds.py` (IdP patches), `test_usage.py` (datasource), `test_provider_catalog.py` (model columns), `test_cli.py` (completion), `test_subscriptions.py` (FP3). |
| FP3 (subscription discovery path) | Confirmed and fixed. A mistyped `--realm` gave "Organization needs one linked local company realm", and a mistyped `--shared-realm` gave HTTP 404. `discover_subscription_groups` now runs `require_realm` (GET only, allowed for `ReadOnlyKeycloak`) on both first. Test: `test_group_discovery_names_a_mistyped_realm`. |
| FP4 (enum prefixes, AWAITING_SUBSCRIPTION) | Checked against `proto/ai_grid/v1/model_type.proto` at `cd03b7f`: `ModelState` values are `MODEL_STATE_*` and `ModelMaasState` values are `MODEL_MAAS_STATE_*`, including `AWAITING_SUBSCRIPTION` ("Routed, but no active MaaSSubscription … covers it"). Docs now cite the proto. A live check is still pending, because `grid-1112` has no models. |
| FP5 (completion in a real shell) | Checked in a real `bash -i`: the `register-python-argcomplete ag ai-grid` registration followed by a Tab request for `ag list re` returns `realms` and `realm`. zsh isn't installed here; the README now says only bash was checked. |

### Not changed, with reasons

| Finding | Reason |
| --- | --- |
| FS4 | Agreed with the review: these are error diagnostics, not next-step hints. |
| FS5 `require_realm` called in three places | Each caller resolves `--realm` differently (prompt, `-i`, read-only discovery), and `keycloak_connection` is also used by realm create/remove, where the realm must not exist yet. A shared connection step would need a "requires realm" flag, which hides the check rather than simplifying it. |
| FS5 `print_catalog` service switch, `enum_label` prefix strings | The switch predates this change; turning it into per-kind column descriptors is a reasonable later refactor, but not needed for these items. `enum_label` takes the proto's own prefix; an enum type for two call sites adds nothing. |
| FS5 `cli.complete()` middle man | Kept deliberately: it keeps the `argcomplete` import lazy, off the normal command path, and gives tests a single seam. |
| FS5 divergent change (one commit, five changes) | Commit structure is the user's call. `3153098` is unpushed and could be split if wanted. |
| FP6 (no live validation) | Read-only live checks on `grid-1112` passed: `ag list realms` (NAME column), the missing-realm error with similar names, the datasource error and an explicit `--datasource`. `grid-1112` has no organizations and no models, so the IdP patch (even a preview) and the populated model columns can't run without creating resources first. That needs the user's approval. |

### Validation of this response

- Full offline unit suite: **1056 passed**.
- Ruff lint and format check (254 files) passed. Strict mypy passed (74 source files).
- CLI reference regenerated; freshness check: 0 changes.
- Real-shell bash completion checked, plus the live read-only checks listed under FP6.
  No live write was made.

## Independent review of current main changes (2026-11-13)

Scope: uncommitted changes against `ai-grid-e2e/main` HEAD `3153098`, including
the new `identity_providers.py`. Existing review text was preserved. Standards
and behavior were checked independently; overlapping findings are reported once.

### Updated GitOps contract

The sibling checkout is on **`nov12` at `595a1e2`**, not `main`. Its console
Application now pins backend PR #86 head `7e848ea` through image digest
`sha256:7f3b0f61e785ab6049a5a6c1e8d47e7c7bf9d524c757dfb9afb3eea0a05408c1`;
the checkout also includes the PR #294 identity changes in `9a3ff0c` and
`63de0ed`. Local GitOps `main` is `28dc10a`, while `origin/main` is still
`7ab1801`. These local refs must not be conflated.

Inspected the matching backend checkout at `7e848ea` and verified that `cd03b7f`
is its ancestor. The updated Application therefore resolves Opus G1 for this
coordinated configuration: IdP updates and the model-status fields exist in the
pinned backend. This is source/configuration verification, not proof that any
cluster has reconciled the image. The generated broker username remains distinct
from `preferred_username`; the tenant helper authenticates using `sub`, so that
static path does not require the local username to match the login name.

### Standards

No additional actionable standards finding in the changed paths. The saved-field
verification requirement in [AGENTS.md:30](AGENTS.md#L30) also supports the behavior
finding below. No speculative refactoring or new confirmation policy is requested.

### Behavior — one finding

**[P2] Normalize explicitly removed defaulted IdP fields**

Location: `src/ai_grid_e2e/provider_guards.py:140–144`. When an existing IdP is
patched with `{"spec":{"identityProvider":{"config":{"defaultScopes":null}}}}`,
merge removes the field and this condition skips normalization. The pinned
backend's `identityProviderToWrite` calls `normalizeIdentityProvider` for existing
IdPs too, restoring the default scopes before saving. `patch_resource` then
compares the unnormalized plan with the saved IdP and raises “Saved patch fields
differ” despite a successful update. The same regression affects null resets of
`title`, `enabled` and `validateSignature`. Normalize explicitly reset fields to
the backend's expected values, or normalize the comparison, while preserving
unpatched stored fields. Add an apply/readback regression, not just a plan test.
This independently confirms Opus R1; it is one defect, not four findings.

The non-string optional-URL failure (R2), permissive value validation (R5), and
generic missing-config diagnostic (R6) also exist in the previous validator and
are not regressions introduced by this diff. Empty/no-op patches, duplicate
reads/copies, and test-builder duplication do not establish another material
correctness defect here. R3/FS1 remains the recorded policy question, not a new
confirmed bug. No evidence was found that R7 breaks the existing supported
reader's permissions; server-side least-privilege validation remains pending.

### Checks actually run

- Full offline unit suite: **1055 passed, 1 failed**. The failure is
  `test_real_worker_protocol_status_and_shutdown_across_processes`; a separate
  `AF_UNIX` bind check confirmed this sandbox returns `PermissionError: Operation
  not permitted`. This is an execution restriction, not a patch finding.
- Ruff lint, formatting (**254 files**), strict mypy (**74 source files**),
  generated CLI-reference freshness (**0 changes**), and `git diff --check`: passed.
- A standalone offline reproduction exercised `patch_resource` with
  backend-equivalent default restoration: each of the four null resets completed
  one write and then failed saved-field verification.
- GitOps `identity-contract-test.py`: passed; `identity-smoke-inputs-test.py`:
  **5 passed**. These are local contract/input checks, not identity acceptance.
- No live login, IdP update, populated model inventory, or resource mutation was
  performed. Fresh-account identity isolation, repeated sign-in, and deployed
  reconciliation remain live-validation prerequisites.

Verdict: **changes need correction for the IdP reset/readback regression**.
No production code, tests, or GitOps files were changed by this review.

## Response to Opus section 23 (2026-11-13)

Reviewed the latest findings against the existing working tree; earlier fixes and
accepted/deferred dispositions remain intact. The contract reference is the user's
GitOps `main` plus PR #294 and backend `cd03b7f` plus PR #86. The coordinated local
GitOps checkout `595a1e2` pins backend `7e848ea`; the matching backend source was
read from the local PR checkout at that exact revision. This does not establish
which image is running on a cluster.

| Finding | Disposition and evidence |
| --- | --- |
| R1 | Fixed. The normalization hook now receives the original patch. Added IdPs get write defaults; existing IdPs normalize only explicitly supplied fields, including null resets of `title`, `enabled`, `defaultScopes` and `validateSignature`, plus trimmed strings. Untouched stored fields and unknown readback fields are preserved. Creation also handles empty/whitespace defaults. Apply/readback regressions use an independent backend-equivalent writer and exercise the successful write followed by verification, rather than just inspecting a plan. |
| R2 | Fixed. String types are checked before URL parsing, and malformed URL parser errors become sanitized `AgError` diagnostics. No supplied URL or credential value is included. |
| R3 / FS1 | Policy question retained. IdP replacement can break every member's sign-in; the warning is not equivalent to exact-target consent. Existing behavior still requires preview/explicit application and warns about that impact. This pass does not invent a new `--confirm-organization` requirement or misuse the cluster confirmation mechanism. The supported operation changes an IdP in place, without deleting the organization or members, and CPA guards issuer changes after first login. Whether all IdP updates (including adding an initial IdP or changing its description) should require exact-target consent remains the recorded user decision; no claim that the reviewer's concern is closed. |
| R4 | Fixed. Empty IdP objects are refused as empty patches. An unchanged merged update, including an empty nested config patch, is refused before Update. Null on an organization without an IdP now reports that there is none to remove; removing an existing IdP retains the explicit refusal. Other changed fields can still be updated when a supplied IdP is unchanged. |
| R5 | Fixed for the identified values. Preview rejects `enabled: false`, non-string title/description/config string values, and non-boolean `validateSignature`. Defaults still permit omitted/null optional fields. This remains focused convenience validation, not a duplicate implementation of every backend constraint; raw provider requests remain available for server-validation probes. |
| R6 | Fixed. Missing/null/non-object complete config reports that config is required and lists the required OIDC fields. Unknown field names retain the Secret-reference diagnostic. |
| R7 | Fixed. Successful group discovery no longer reads the shared realm root and reads the selected company realm once. Only ambiguous/missing-link errors check an explicitly selected realm; shared-path HTTP 404 checks whether the realm exists before naming it missing, preserving other 404 errors. Existing typo regressions pass, and a limited-reader regression refuses any shared-root GET. Actual deployed least-privilege permissions remain unverified. |
| R8 | Fixed. Removed the extra copy and function-local import; `identity_provider` owns the copy. |
| R9 | Refactor not adopted. The usage builder makes a single context with parameterized provider settings; the environment builder exposes cluster overrides and returns editable data; the configuration fixture sets up multiple contexts and connection defaults. Their YAML envelopes overlap, but there is no behavior defect. A parameterized shared builder is reasonable future cleanup; replacing all three interfaces is unnecessary for these fixes. No cross-test imports were added. |
| G1 / FS3 / FP4 | G1 remains resolved by the user's contract choice. Guides and the reviewed/generated organization patch reference now cite PR #86/#294 and the coordinated GitOps pin, and distinguish source verification from deployed validation. Populated model output and an actual IdP patch remain pending live validation. |
| K1 | Static compatibility recheck completed; live acceptance pending. Reference-realm creation writes only the company realm. Native company-user creation uses company credentials, roles and groups and verified supplied email, independently of the shared broker. PR #294 and backend PR #86 generate the broker's local username using `${UUID}` while importing `preferred_username` separately. Browser automation submits the configured company login, then binds/rechecks the authenticated `sub` (`TenantAPI.authenticate`, `WorkerBrowser.bind`); it does not equate the broker username with the company username. The GitOps rendered identity-contract check and five smoke-input tests passed. Fresh-account login, repeat sign-in, identity isolation and real provisioning against the reconciled deployment are still required; these source/input checks are not those acceptance results. |

### Validation

- Before fixing, the focused resource-kind run produced **18 failures**, reproducing
  saved-field mismatches, URL tracebacks, invalid previews and empty-patch behavior.
  The separate limited-reader test also failed on the shared-root read before its fix.
- Full unit suite: **1077 passed, 1 failed** inside the sandbox. The sole failure was
  the known browser-worker Unix-socket restriction; that exact test passed when
  rerun with approved execution outside the sandbox (**1 passed**). JUnit files:
  `.reports/opus-remediation-unit.xml` and `.reports/opus-remediation-worker.xml`.
- After the final diagnostic/no-op refinements, affected resource-kind,
  subscription and organization suites: **145 passed**.
- Ruff lint and format check: passed (**254 files**). Strict mypy: passed
  (**74 source files**). CLI reference regenerated (**1 page changed**), freshness
  check passed (**0 changes**); `git diff --check` passed.
- GitOps rendered identity-contract check: passed. Identity smoke-input tests:
  **5 passed** (pytest reported an unwritable parent cache directory; tests passed).
- No live login, IdP write, model deployment or customer resource mutation was made.
  No commit or external review comment was published.
