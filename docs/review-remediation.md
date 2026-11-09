# Opus remediation plan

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
