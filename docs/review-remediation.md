# Opus remediation plan

## Active implementation pass

Apply the self-review and Opus section 14 findings in order, running focused
regressions after each step and updating the response log with evidence:

1. **Safety (SR1, CP2, CS1):** block active-model capacity withdrawal, validate
   resulting organization names/protections and require `-i` for typed prompts.
2. **Recovery (SR2, CS6):** preserve one-time key responses across audit failures
   and retain sanitized cleanup causes.
3. **Ownership storage (SR3):** strict private reads, record validation and shared
   atomic writes.
4. **Networking (R3):** explicit environment-selected proxies for HTTPX and
   Playwright, including session compatibility and secret-safe references.
5. **Reusable operations (SR4, R2):** extract organization/patch operations into
   library functions; type command state and preserve replay/connection lifetimes.
6. **CLI consistency (CS2–CS5):** share gateway resolution, replay, prompts and
   parser-derived audit option policy.
7. **Policy and closure (CP1, CP3):** record the already-authorized opt-in insecure
   lab behavior; document the accepted realm/CPA reconciliation window. Refresh
   guides/generated references and run all configured checks.

Status: steps 1–7 implemented; final verification recorded below. Live deployments and external schema/account prerequisites
remain separate; this pass does not require live resource changes.

Source: [review-by-opus.md](../review-by-opus.md), including all three follow-ups.
Decisions and evidence: [review-by-sol.md](../review-by-sol.md).

Work in this order, validating each affected interface before continuing:

1. **Reconcile all findings.** Recheck S1, A1–A12, B1–B8, T1–T5, D1–D5 and P1
   against current code. Preserve reviewer prose and historical validation snapshots.
   Distinguish implemented fixes, disagreement, and external prerequisites.
2. **Access interfaces (Q2–Q4).** Separate optional overrides from resolved targets;
   avoid duplicate provider resolution; keep configuration errors useful to Python
   callers. Retain discovery lifetimes where temporary cluster credentials require
   them. Evaluate each proposed interface change against existing callers.
3. **Connections and imports (Q1, Q5, Q9).** Centralize TLS/HTTP policy, shared cluster
   selection/discovery and CLI support. Remove command-module imports of the root
   CLI and enforce layering with an offline check.
4. **Output and local state (Q6, Q7).** Share table formatting, expose normalized
   tenant subscription data without losing native responses, consolidate private
   filesystem operations and add explicit stable storage roots.
5. **Inference and complexity (Q8, Q10).** Share chat-request validation across the
   CLI and smoke helper; retain raw negative-probe access. Avoid generalizing the
   run receipt without a second resource use case.
6. **Close the review.** Update every finding's disposition with implementation
   evidence or the full reason for declining/deferment. Refresh task/common docs
   and generated references. Run lint, format, types, offline tests, reference and
   local-link checks. Report live prerequisites separately.

No live resource changes are needed for this refactor. A baseline commit,
least-privilege account provisioning and authoritative product schema validation
require separate handling; they must not be silently described as fixed.

## Completion snapshot (2026-11-09)

Steps 1–6 are complete for this remediation pass. All **42 findings** have an
individual disposition in the response, including Q1–Q10 and explanations for
partial, declined and deferred recommendations. Completion of the review pass does
not mean every recommendation was implemented.

Validation: **788 offline tests passed**, with **86% coverage**; Ruff lint/format,
strict mypy, generated command-reference freshness and local Markdown path/heading
checks passed. The two live smoke cases skip without explicit live opt-in; no live
acceptance result is claimed.

Outstanding work remains explicit:

- **S1/R1 is now closed:** existing commit `3e2d157` establishes the baseline.
  The working tree was clean at the start of the fourth-pass recheck.
- **A11:** design and migrate general opt-in run ownership across utility receipts;
  current smoke isolation does not implement a global `AG_RUN_ID` contract.
- **A9/T1:** obtain authoritative deployed-version API schemas and validate against
  them; offline fakes cannot establish the deployed product contract.
- **A12:** provision and verify a directory reader's actual server permissions.
  Code now refuses administrator-password/bootstrap fallback for read discovery.
- **T1:** execute configured functional/API and UI smoke against real backends.

Intentional alternatives and declined suggestions are fully explained in
[the complete assessment](../review-by-sol.md#complete-reassessment-including-opus-section-11-2026-11-09).

The [fourth-pass response](../review-by-sol.md#recheck-of-opus-fourth-pass-section-12-2026-11-09)
also accepts **R2**, typed CLI command-state cleanup when the adapters are next
touched, and **R3**, explicit proxy support. R3 remains an open compatibility gap;
documenting the direct-only HTTPX policy did not make it a user requirement.

## Self-review follow-up

The [independent self-review](../review-by-sol.md#independent-self-review-with-opus-fifth-pass-2026-11-09)
found additional open work after the completed remediation pass. Fix in this order:

1. **SR1:** prevent enabled/role changes from bypassing active-model withdrawal
   checks when the model's name selector still matches.
2. **SR2:** preserve a successful one-time key response and its recovery receipt
   when a post-response audit write fails.
3. **SR3:** migrate ownership inventories to strict private-file readers and
   validate local record shapes.
4. **R3:** add explicit proxy support across HTTPX/browser paths.
5. **SR4/R2:** extract organization/patch library operations and type the CLI state
   passed between their adapters.

These are review findings, not implemented fixes. The existing 788-test suite
passes, but offline probes demonstrate the missing SR1–SR3 cases.


## Implementation completion

The active pass implements SR1–SR4, R2–R3, CS1–CS6 and CP2. CP1 records existing user
authorization; CP3 remains an explicitly documented accepted limitation. See the
[item-by-item implementation response](../review-by-sol.md#implementation-response-to-self-review-and-opus-section-14-2026-11-09)
for changes, regression coverage and full reasons for intentional alternatives.
External schema/account/live-run prerequisites from the earlier pass are unchanged.

### Final validation of the active pass

- **821 offline unit tests passed**, with **86% coverage** (55.18 seconds).
- Ruff lint and formatting (251 files), strict mypy (71 source files), generated
  command-reference freshness and `git diff --check` passed.
- Local Markdown paths and heading links passed validation.
- The two live smoke cases skipped without live opt-in. No live mutations,
  backend acceptance run or real proxy validation was performed.

The earlier completion snapshots describe their dated passes; this is the final
validation result for the implementation completion above.

## Architecture follow-up (Opus sections 15–16)

The implementation order is **AR2 → AR1 → AR3**. Interfaces were chosen as follows:

1. **AR2 — invocation:** retain read-only parsed selections and one typed resolution
   state containing independent provider, directory and tenant targets. Interactive
   choices create replacement values. Connection replays read resolved targets;
   they do not depend on overwritten parser fields. Direct CLI-adapter callers may
   convert a Namespace with `invocation`; product tests use the existing libraries.
2. **AR1 — mutation runner:** own preview placement, dry-run/apply selection,
   exact-target consent, execution replay and final rendering. Adapters supply the
   summary, guarded operation, replay fields and resource-specific rendering.
   Domain checks remain in library operations. All seven mutation paths use it.
3. **AR3 — browser sign-in:** own launch policy, navigation, automatic/manual
   authentication and sanitized browser errors in `browser_login`. Both ephemeral
   connections and the daemon call it. The daemon retains process, lease, identity
   and idle management. `TenantTarget` stays typed into the tenant transport.

AR1–AR3 are implemented. CP2's organization rename protection remains covered by
its existing regression tests. AR4–AR5 are explicitly deferred with reasons in the
[architecture response](../review-by-sol.md#architecture-response-to-opus-sections-1516-2026-11-09).
The user confirmed Keycloak as the permanent reference customer IdP, with
production customers bringing their own IdP. Direct user/group management remains
supported; AR6’s
boundary-based deferral is superseded and its library extraction is accepted
follow-up work. This policy change does not implement that refactor.
No withdrawn MU proposal is reintroduced. Validation results follow there.

Final checks: **848 offline tests passed, 87% coverage**; Ruff lint/format,
strict mypy, generated-reference freshness, local Markdown paths/headings and
`git diff --check` passed. No parsed option-field writes remain. Both live smoke
cases skipped without opt-in; no live acceptance or resource changes are claimed.


## Current recheck: Opus sections 17–18

1. **AR6:** extract `plan_user_patch(kc, options, patch)` and
   `apply_user_patch(kc, plan)` into the Keycloak user library. Retain a private
   snapshot, recheck it before writes, preserve unrelated fields and grants, and
   verify readback. Extract projected realm/user/group inventory into reusable
   directory functions. Keep parsing, output, consent and replay in CLI adapters.
2. **I1/V1:** move directory-specific replay and error mappings out of shared CLI
   support, add an import-layer regression, and remove unused confirmation exports.
3. **V2:** use explicit resolved targets in the touched adapters and replay helper;
   retain the documented fallthrough only for existing callers.
4. **V3/V4/V5:** keep the runner interface stable; record existing explicit TLS
   authorization without requesting it again. Do not bundle a repository-wide
   commit into this implementation recheck. Keep AR4/AR5 and external validation
   prerequisites at their agreed triggers.
5. Update reusable-operation documentation and the response log; run focused
   tests, then static checks and the full offline suite. No live mutations.


### Sections 17–18 completion

AR6, I1 and V1 are implemented. V2 is adopted in touched adapters/replay without
removing the compatibility surface. V3 remains a watch item; V4 records existing
session authorization, and V5 remains a process deferral. The latest
[item-by-item response](../review-by-sol.md#recheck-of-opus-sections-1718-2026-11-09)
records implementation evidence and the reasons for each retained alternative.

Validation: **892 offline tests passed, 88% coverage**; Ruff lint/format, strict
mypy, generated command-reference freshness and `git diff --check` passed. No live
resource changes or backend acceptance results are claimed.
