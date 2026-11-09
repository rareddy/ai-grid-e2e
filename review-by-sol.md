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
