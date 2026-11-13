# Principal-engineer review: ai-grid-e2e

| | |
| --- | --- |
| Reviewer | Claude (Opus 5.5), at the user's request |
| Date | 2026-11-08 |
| Scope | All of `src/`, `tests/`, `docs/`, `README.md`, `AGENTS.md`, `Jenkinsfile`, `pyproject.toml`, `examples/` (working tree; nearly everything is uncommitted) |
| Method | Read the source and docs, ran the full static/test pipeline, and probed the CLI (`--help`, option rejection) to confirm the UX findings. No live environment was used. |
| Follow-on | Sections 1–8 are the original review; line numbers refer to the tree before the response. [Section 9](#9-follow-on-reviewer-response-to-review-by-solmd-2026-11-08) gives verdicts on `review-by-sol.md`; [section 10](#10-second-follow-on-sols-response-to-9-2026-11-08) verifies its follow-up and adds P1; [section 11](#11-third-pass-python-code-quality-after-the-access-layer-refactor-2026-11-09) is a Python code-quality pass (Q1–Q10); [section 12](#12-fourth-pass-sols-complete-reassessment-2026-11-09) verifies Sol's complete reassessment and adds R1–R3; [section 13](#13-fifth-pass-the-baseline-commit-and-sols-12-response-2026-11-09) verifies the baseline commit; [section 14](#14-sixth-pass-two-axis-code-review-of-the-full-baseline-2026-11-09) is a two-axis (standards and spec) review of the full baseline; [section 15](#15-seventh-pass-architecture-deepening-opportunities-2026-11-09) lists architecture deepening opportunities (AR1–AR6); [section 16](#16-multi-user-view-user-decisions-2026-11-09) records the user's multi-user decisions; [section 17](#17-eighth-pass-sols-implementation-and-architecture-responses-2026-11-09) verifies Sol's implementation of AR1–AR3 and the §14 findings; [section 18](#18-keycloak-boundary-clarified-impact-on-the-review-2026-11-09) applies the clarified Keycloak reference-IdP boundary; [section 19](#19-ninth-pass-sols-recheck-of-sections-1718-2026-11-09) verifies AR6, I1 and V1; [section 20](#20-ar4-and-ar5-implemented-by-opus-notes-for-verification-2026-11-09) records Opus's own AR4/AR5 implementation for independent verification; [section 21](#21-tenth-pass-sols-independent-verification-of-section-20-2026-11-09) reviews Sol's verification and fixes; [section 22](#22-eleventh-pass-two-axis-review-of-3153098-ag-cli-to-do-items-2026-11-13) is a two-axis review of commit `3153098` (ag CLI to-do items); [section 23](#23-twelfth-pass-sols-response-to-22-checked-against-gitops-main-2026-11-13) checks Sol's response against the contract pinned by `ai-grid-cluster-gitops` `main`; [section 24](#24-thirteenth-pass-sols-23-fixes-and-adoption-of-gitops-pr-294--backend-pr-86-2026-11-13) verifies Sol's §23 fixes, corrects G1 and adopts gitops PR #294 / backend PR #86. The response log reflects all of them. |
| Review frame | The current phase builds the **utility framework**. It has three consumers, all first-class: (1) people doing **manual testing** through the `ag` CLI, which is meant to feel like `kubectl`; (2) unattended **Jenkins/CI** runs; and (3) the **later functional/scenario tests**, which will call the same Python helpers. Product tests are intentionally out of scope for now, so their absence is not a finding. Findings are judged against all three consumers. **Added 2026-11-09:** the framework supports a **multi-user view**: a run covers many personas, **each test runs as a single persona**, and the persona comes from the configuration file; see §16. |

**How to use this document.** Each finding has an ID, evidence (`path:line`), impact
and a recommendation. To fix or dispute one, fill in its row in the
[response log](#response-log-fix-or-rebuttal) at the end. Rebuttals are welcome:
several findings are judgment calls, and the authors may have context the reviewer lacks.

---

## 1. Executive summary

The code is careful and security-conscious. Secrets stay out of argv and logs, files
are written `0600`/`O_NOFOLLOW`, TLS is verified by default, and destructive
operations require an exact-target confirmation. Every check is green:

| Check | Result |
| --- | --- |
| `ruff check .` / `ruff format --check .` | pass (147 files) |
| `mypy` (strict) | pass (45 source files) |
| `python -m ai_grid_e2e.cli_reference --check` | pass (0 changes) |
| `pytest tests/unit` | **693 passed** in ~38 s |

Measured against its three consumers (manual CLI users, CI, and later tests), though,
there are structural problems:

1. **The library and the CLI aren't separated.** Connection setup, configuration and
   error handling are tied to `argparse.Namespace` and CLI output conventions. The
   helpers turn HTTP status codes into message text and drop headers. Code can't
   reuse them without imitating the CLI, and a manual tester can't see why a request
   was refused (denial, quota, which spoke served it). This is the most important thing
   to fix while the framework is still being shaped.
2. **The kubectl-style surface is inconsistent.** Read commands advertise delete
   flags, `-o` is accepted but ignored in places, and help text is copied from the
   wrong resource (B1, B2, B8). For a CLI people use by hand, these matter as much as
   internal design.
3. **The design is heavier than the job needs.** Examples: a custom Unix-socket browser
   daemon, about 1,200 lines of unreachable legacy Keycloak write code that falls outside
   the agreed API boundary, seven divergent protected-resource lists, five pagination
   loops, about six hand-written replay builders, and client-side re-implementations of
   server validation.
4. **The unit tests mostly re-check the implementation.** The fakes were written alongside the
   clients they test, with no external contract (proto/OpenAPI). About 130 assertions
   match exact error prose, and test modules import each other instead of sharing a
   `conftest.py`.

**Verdict:** these are solid individual tools, but the framework underneath needs
reshaping before it grows further. Each new command currently copies the same
CLI-coupled patterns. Do the stabilization and foundation phases in
[section 8](#8-prioritized-remediation-plan) before adding more utilities: a thin,
consistent CLI over a typed library serves manual testers, CI and the later tests
alike.

### Size by area

| Area | Lines | Notes |
| --- | ---: | --- |
| CLI layer (`cli.py`, `*_cli.py`, prompts) | 3,649 | `cli.py` alone is 1,118 |
| Keycloak layer (`keycloak/`) | 3,155 | about 1,200 are unreachable from the CLI (see A4) |
| Browser/tenant auth (`browser_*`, `tenant*.py`) | 1,384 | includes the 731-line session daemon |
| Provider domain (`provider`, `subscriptions`, `models`, `usage`, `patching`) | 1,202 | the most reusable part |
| CLI reference generator plus prose data | 920 | `cli_reference_data.py` is 651 lines of prose in Python |
| Unit tests | 8,104 | about 760+ lines target the dead legacy paths |
| Docs (`docs/*.md`, excluding generated pages) | 2,103 | plus 50 generated `docs/cli/*.md` pages |

---

## 2. Strategic findings

### S1. Nearly all work is uncommitted — **High**

- **Evidence:** `git status`: `src/`, `tests/`, `docs/`, `AGENTS.md`, `Jenkinsfile`, `pyproject.toml` and
  `uv.lock` are untracked. The only commit is `d963a88 Initial commit`.
- **Impact:** There is no history, no reviewable diffs, and no way to bisect or revert.
  One accidental `git clean` would lose 20k+ lines.
- **Recommendation:** Commit now, ideally as a few slices (support core → provider
  utilities → tenant/browser → docs). Then do the deletions in A4 as their own
  reviewable PR.

---

## 3. Architecture findings

### A1. The library API is tied to `argparse.Namespace` — **High**

- **Evidence:** `provider_cli.provider_connection(args)` (`provider_cli.py:23`),
  `resolve_provider_target(args)` (`:102`), `cli.keycloak_connection(args)` (`cli.py:677`),
  `cli.resolve_target(args, stack)` (`cli.py:501`) and `tenant_auth.settings(args)`
  (`tenant_auth.py:55`) all take and **mutate** the Namespace. For example,
  `args.context = None` and `args.provider_url = discovered` (`provider_cli.py:144`,
  `:69`). `directory_cli`, `model_cli` and `subscription_cli` import functions back from
  `cli.py`, and the resulting import cycles are broken with function-level imports.
- **Impact:** `AGENTS.md` asks for "reusable Python helpers beneath commands so later
  tests can call the same operations". Today a pytest fixture, a Jenkins helper script
  or a tester's Python REPL can't get a `Provider`, `Keycloak` or `TenantAPI` without
  building a fake Namespace with about 20 attributes. The coupling also hurts the CLI:
  target resolution runs differently per command family (`resolve_target` vs.
  `resolve_provider_target` vs. `tenant_auth.settings`), so the same flags (`--context`,
  `--cluster`, `--kubeconfig`) resolve differently depending on the command.
- **Recommendation:** Add typed, frozen config objects (`ProviderTarget`,
  `DirectoryTarget`, `TenantTarget`, `GatewayTarget`) built by
  `resolve_*(environment, overrides) -> Target`, and plain factories
  (`open_provider(target) -> ContextManager[Provider]`). The CLI maps args to overrides
  and nothing else, so every command resolves `--context`, `--cluster` and
  `--environment-context` the same way, as kubectl does. Module rule: domain and
  transport modules never import `argparse` or `ai_grid_e2e.cli`.

### A2. One misnamed error type is used everywhere — **High**

- **Evidence:** `KeycloakError` is defined in `keycloak/transport.py:10`. It is raised
  for YAML problems (`environment.py`), provider HTTP failures (`provider.py`), inference
  (`inference.py`), browser sessions and validation. As a result, almost every module
  imports `ai_grid_e2e.keycloak.transport`.
- **Impact:** Callers can't tell apart "bad input", "401", "403", "429", "transport
  failure" and "product contract violation" except by matching message text, which is
  why the tests assert on prose (T3). The layering is inverted: the environment and
  provider layers depend on the Keycloak package.
- **Recommendation:** Add `ai_grid_e2e/errors.py`:
  `AgError` → `ConfigError`, `ValidationError`, `ConfirmationError`,
  `TransportError`, `HttpStatusError(service, status, code)`,
  `ContractError`, `AuthenticationRequired`. Keep the messages sanitized and put the
  machine-readable fields in attributes. For a migration period, `KeycloakError` can be
  an alias of `AgError`.

### A3. Helpers discard what E2E assertions need — **High**

- **Evidence:** `inference.chat()` raises on any non-2xx with only the status inside a
  string (`inference.py:73`) and never exposes response headers. `TenantAPI.request()`
  does the same (`tenant.py:51`) and returns `None` for every 404 on GET/DELETE.
  `Provider.call()` behaves the same way.
- **Impact:**
  - **Manual testers:** `ag query` can't show *why* a request failed or which spoke
    served it. A tester checking "is quota enforced?" sees `Inference failed (HTTP 429);
    body omitted` and has no headers (rate-limit, routing/attribution) and no error code.
  - **Later tests:** the P0 cases must assert *refusal with a specific status*
    (entitlement denial, quota 429, revoked key 401/403). `AGENTS.md` also requires
    "serving-spoke attribution with headers, traces, or provider logs". The current
    helpers can't support either without a rewrite.
- **Recommendation:** Split each client into two levels:
  1. a raw level that returns `Response(status, headers, json, elapsed)` and never raises
     on HTTP status, and
  2. a convenience level (current behavior) built on the raw level for the CLI.

  Tests use the raw level for negative and attribution assertions. In the CLI, add
  kubectl-style verbosity (`-v`/`--verbose`, like `kubectl -v=6`) that prints status,
  an allowlist of non-secret response headers and the product's error code, and include
  the status in `-o json` output for `ag query`. Also stop collapsing 404 into `None`
  at the transport layer; do that at the call sites that mean "optional".

### A4. About 1,200 lines of unreachable legacy Keycloak write code, outside the API boundary — **High**

- **Evidence:**
  - `keycloak/organizations.py` (694 lines): `plan_organization`, `apply_organization`,
    `remove_organization`, `legacy_receipt` and others are referenced only by
    `tests/unit/test_organizations.py`. The CLI imports only `OrganizationOptions` (used
    as a type in `replay_arguments`) and `removal.py` imports `receipt`.
  - `keycloak/realm.py:590-767`: `apply_legacy_realm`, whose docstring says "retained
    for legacy inventory regression fixtures". The `connect_to_grid` branch of
    `plan_connection` (about 150 lines) is reachable only through it, because
    `plan_realm` rejects `connect_to_grid`.
  - `keycloak/removal.py:100-363`: the `realm_only=False` path. The CLI always passes
    `realm_only=True`.
  - About 760+ lines of tests (`test_organizations.py`, most of `test_identity_contract.py`,
    the `realm_only=False` cases in `test_realms.py`).
  - Leftovers: `--connect-to-grid` in the audit allowlist (`audit.py:158`),
    `connect_to_grid` defaults in `cli.py:273-281`, and the README's "old
    `--connect-to-grid` workflow" paragraph.
- **Impact:** This code writes directly to Keycloak organizations, IdPs and mappers,
  which is exactly what `AGENTS.md` says not to extend. It inflates review and
  maintenance cost, makes `realm.py` hard to read, and its fixtures shape the shared
  test fakes.
- **Recommendation:** Delete it, keeping only what realm removal needs. Better still,
  replace the legacy Keycloak-receipt dependency check in `plan_realm_only_removal` with
  a CPA query ("does any Tenant's issuer reference this realm?"), which matches the
  CPA-owns-organizations boundary. Git history (once S1 is done) keeps the old code
  available.

### A5. The browser-session daemon is heavier than needed for what it provides — **Medium**

- **Evidence:** `browser_sessions.py` (731 lines) implements a detached worker
  process (`start_new_session=True`), a JSON-lines RPC protocol over a Unix socket,
  lock files, metadata binding and a single-threaded accept loop.
  - There is no idle timeout. The worker and its Chrome run until `ag logout`
    (`browser_sessions.py:614`).
  - One client is served at a time, with a 600 s per-connection timeout (`:616`). A
    hung or slow client blocks every other command that uses that session.
  - The password is sent to the worker over the socket (`credentials` in `acquire`).
- **Context:** Named sessions that persist between commands are the right feature for
  a kubectl-like CLI used by hand: `ag login --session acme-alice` once, then many
  commands, like a kubeconfig context. The finding is about *how* it's built, not
  whether it should exist.
- **Impact:** This is a lot of bespoke concurrency and IPC code to own. A hung command
  blocks the session for every other terminal for up to 10 minutes. A forgotten session
  keeps Chrome running indefinitely on a laptop, and in Jenkins a missed `ag logout`
  leaves orphaned Chrome processes on the agent. Later pytest scenarios will hold
  browser contexts in-process through `pytest-playwright`, so the daemon only serves the
  CLI.
- **Recommendation:**
  - **Preferred:** keep the same `--session` UX but persist through Playwright's
    `launch_persistent_context(user_data_dir=.state/browser/<session>)` in a `0700`
    directory. There is no long-lived process: each command opens the profile, verifies
    the subject as today, works, and closes. A file lock on the profile replaces the
    socket serialization. Cookies at rest in a private directory are comparable to the
    kubeconfig tokens the tool already handles.
  - **If the daemon stays:** add an idle timeout (for example 30 min, refreshed on use),
    a per-request deadline instead of the 600 s connection timeout, a visible
    `ag get sessions` age/idle column, and `ag logout --all` in the Jenkins
    `post { always }` block.
  - **Later tests:** session-scoped, per-persona Playwright contexts in `conftest.py`
    built on the same login helper (`browser_login.automatic_login`).

### A6. `cli.py` is a god module with stringly-typed dispatch, rendering and replay — **Medium**

- **Evidence:**
  - Dispatch: `run()` (`cli.py:988-1087`) branches on `args.kind` strings that are set
    or overwritten with `set_defaults(kind=...)` in various places.
  - Rendering: `show()` (`cli.py:419-498`) renders by probing which keys exist in a
    summary dict.
  - Replay: arguments are rebuilt by hand in `cli.replay_arguments` (135 lines, covering
    realm, user, group, subscription and organization), and again in `catalog_cli`,
    `api_key_cli`, `tenant_auth.browser_login_replay`, `model_cli` and others.
  - Naming: `realm_arguments()` configures users, groups and subscriptions too.
- **Impact:** Adding a command means editing about five places. Replay can silently
  drift from the parser, and nothing tests that the two match.
- **Recommendation:**
  - Use a command registry: each command module exposes `register(subparsers)` and calls
    `set_defaults(handler=fn)`, and `run()` calls `args.handler(args)`.
  - Generate replay from the parser: walk `parser._actions`, take each action's value
    from the Namespace, and redact actions marked `secret=True`. The same metadata can
    replace the hand-maintained audit allowlist (`audit.py:45-166`).
  - Add one shared `preview → confirm → apply → verify` helper. There are currently at
    least four confirmation implementations: `cli.confirm_removal`,
    `resource_cli.py:189-194`, `api_key_cli.py:139-145`, plus the model and organization
    commands.

### A7. Seven divergent protected-resource lists — **Medium**

- **Evidence:**

  | Location | Values | Case handling |
  | --- | --- | --- |
  | `keycloak/removal.py:101`, `:374` | main, master, saas, grid-tenant-1-idp, grid-tenant-2-idp | exact |
  | `keycloak/organizations.py:26` | master, saas, main, grid-tenant-1, grid-tenant-2 | lower |
  | `organization_cli.py:23` | above plus "grid tenant 1/2" | casefold |
  | `resource_cli.py:152-164` | inline copy of the above | casefold |
  | `keycloak/groups.py:41` | master, main, saas, shared | exact |
  | `keycloak/users.py:61` | master, main | exact |
  | `directory_cli.py:21` | master, main, saas, shared | exact |
- **Impact:** `AGENTS.md` asks to protect "`saas`, `main`, built-in/shared realms and
  the other configured protected resources", but nothing can be configured, and each
  command protects a different set. The next seeded tenant (`grid-tenant-3`) has to be
  added in up to seven places.
- **Recommendation:** Add one `policy.py` with `is_protected(kind, name)` that applies
  case-insensitive defaults plus a `protected:` section in `.config/ai-grid.yaml`
  (realms, organizations, clusters, namespaces). Call it from every mutating plan.

### A8. Client-side re-implementation of server validation — **Medium**

- **Evidence:**
  - A full Kubernetes quantity parser (`models.py:16-46`).
  - DNS-label, int32 priority and 8784 h window caps (`subscriptions.py:117-151`).
  - URI scheme allowlists (`models.py`) and the CPA IdP field allowlist
    (`organization_cli.py`).
  - Re-validation of every response field shape (`tenant.py:83-177`).
- **Context:** Early, friendly validation does help a person typing commands by hand;
  `kubectl` validates client-side too. The problem is that this validation is
  *authoritative and unbypassable* in a tool whose job includes testing the server.
- **Impact:**
  - **Testers can't probe server validation.** A manual tester can't use `ag` to check
    whether CPA rejects an invalid quantity, an over-long window or an unusual URI
    scheme, and later negative tests can't go through the shared helpers either.
  - **It drifts from the server.** When the product relaxes a rule, the tool rejects
    valid input; when the product tightens one, the tool still passes it and the user
    gets a less helpful server error.
- **Recommendation:**
  - Keep hard client checks only where they protect safety: secrets, protected targets,
    TLS, confirmation, and response-shape checks the tool needs in order to act.
  - Downgrade business-rule checks to a lint-like pre-flight that warns, plus a
    kubectl-style `--validate=false` (or `--validate=warn`) to send the request
    unchanged.
  - Put the validators in the library, not the CLI, so code paths can choose whether to
    use them.

### A9. Untyped dicts throughout the domain model — **Medium**

- **Evidence:** `Plan.state: dict[str, Any]` everywhere, summaries as `dict[str, Any]`,
  and `Environment.keycloak/provider/tenant: dict[str, Any]`. Configuration also carries
  magic keys such as `config["manual_login"]`, `config["password_input"]` and
  `config["environment_scope"]` (`tenant_auth.py:55-137`).
- **Impact:** `mypy --strict` passes but protects little. A typo in a key becomes a
  runtime `KeyError`, which the catch-all in B3 then reports as "unexpected
  configuration/response shape".
- **Recommendation:** Use `TypedDict`s (or small dataclasses) for the CPA resources
  actually consumed (Tenant, Subscription, Model, Cluster, AuthPolicy) and for each
  configuration section. Parse once at the boundary.

### A10. Pagination is implemented five times — **Low**

- **Evidence:** `Keycloak.all` (`transport.py:144`), `Provider.items` (`provider.py:117`),
  ListMembers (`resource_cli.py:99-128`), `TenantAPI.keys` (`tenant.py:105`) and the
  usage queries. Each has slightly different consistency checks.
- **Recommendation:** Use one generic `paginate(fetch_page, page_size, max_items)` with
  the strictest consistency checks.

### A11. Ownership is per tool, not per run — **Medium**

- **Evidence:** Markers are random per resource: `ag-subscription:<uuid>`
  (`subscriptions.py:375`), `ag-model:<uuid>` (`models.py:201`), and the realm and user
  owner attributes. Any marker matching the pattern counts as owned
  (`subscriptions.py:296`). Nothing records which run created what.
- **Impact:** `AGENTS.md` asks to "Prefix test-owned resources with `qe-` and a unique
  run identifier … keep cleanup restricted to the run's ownership inventory." Today one
  engineer's cleanup can remove another concurrent run's resources, and a fixture can't
  ask "what did *this* run create?".
- **Recommendation:** Introduce `AG_RUN_ID` (default: a generated ID; Jenkins:
  `BUILD_TAG`). Stamp it into the owner marker (`ag:<run-id>:<uuid>`) and the `qe-`
  name prefix, and keep a per-run inventory file that fixtures use for teardown.
  Cleanup outside the current run then needs an explicit `--run-id` or
  `--allow-unmanaged`.

### A12. The "read-only" Keycloak exception runs with master-admin credentials — **Medium**

- **Evidence:** Subscription creation uses `resolve_target` and `keycloak_connection`
  (`subscription_cli.py:144-145`). The `credentials()` chain falls back to the bootstrap
  admin read from the cluster Secret (`cli.py:403-407`, `discovery.py:105`).
- **Impact:** The approved exception is read-only only because the code is written that
  way, not because the credential limits it. A bug in the group-discovery path would run
  as master admin.
- **Recommendation:** Document and prefer a dedicated least-privilege service account
  (`view-realm`, `query-groups`, `view-users`) for subscription group discovery, and keep
  the bootstrap-secret fallback for realm utilities only.

---

## 4. Correctness and UX defects (verified)

### B1. Read-only commands advertise write and delete flags — **High (UX/safety)**

- **Evidence (reproduced):**
  - `ag list realms --help` lists `--apply`, `--dry-run`, `--confirm-realm` and
    `--allow-unmanaged`. `ag list users --help` lists `--confirm-user` and
    `--allow-unmanaged`.
  - Cause: `cli.py:128-131` reuses `realm_arguments(..., creating=False)`, which means
    the *remove* variant.
  - `ag patch model|subscription|organization --help` lists `--confirm-cluster`
    (`resource_cli.py:57`).
  - The generated docs repeat the problem (`docs/cli/ag-list-realms.md:12,34,36`).
- **Impact:** A reader of the help or docs may think `list` can delete. The flags are
  ignored, which also means a script passing them gets no error.
- **Recommendation:** Build read parsers from read-specific argument sets. Add a test
  that every `get`/`list` subcommand has no `--apply` or `--confirm-*` option.

### B2. `ag list organizations` advertises 14 options that are always rejected — **Medium**

- **Evidence (reproduced):** `cli.py:110` calls `model_list_arguments(organizations)`, so
  the help shows `--session`, `--username`, `--tenant-url` and others, and the positional
  is described as "Optional exact model ID from the available list". Running
  `ag list organizations --session x` fails with "Options --session do not apply to --as
  provider".
- **Recommendation:** Register only provider options for organizations, clusters and
  members, and fix the positional help. With A6 this follows naturally.

### B3. A catch-all hides programming errors behind a misleading message — **High**

- **Evidence:** `cli.py:1080-1086` catches `KeyError`, `TypeError`, `ValueError` and
  `AttributeError` from *every* command and prints "unexpected configuration/response
  shape; verify the target Keycloak version". It prints no traceback, and the audit
  records no exception type.
- **Impact:** A bug in the provider, tenant or inference code looks like a Keycloak
  version problem. Debugging needs a code change.
- **Recommendation:** Validate response shapes at the parsing boundaries (A9) and let
  other exceptions propagate. Add `--debug`/`AG_DEBUG=1` to print the traceback, and
  always record `exception_type` plus the failing module and function in the audit log.
  Change the message to refer to the actual service.

### B4. Diagnostics throw away safe, actionable detail — **Medium**

- **Evidence:**
  - `keycloak/discovery.py:35`: every `oc` failure becomes "Cluster read failed",
    whether it was NotFound, Forbidden or Unauthorized.
  - `environment.py:198-200`: every `KeyError` or `TypeError` in the YAML becomes "Cannot
    load environment; compare its YAML with the example".
- **Recommendation:** Classify `oc` stderr into NotFound, Forbidden, Unauthorized,
  connection or timeout (after sanitizing), and name the missing or mistyped YAML key
  path. Neither contains secrets.

### B5. Patching a cluster requires empty global catalogs — **Medium**

- **Evidence:** `resource_cli.cluster_guard` (`resource_cli.py:62-88`) refuses any
  label change while *any* model or *any* subscription exists anywhere.
- **Impact:** `ag patch cluster` can't be used in any populated environment, including
  the planned expansion and failover scenarios. The guard is so broad that people will
  stop using the command rather than rely on its safety.
- **Recommendation:** Scope the guard to models placed on *this* cluster (and to the
  last-ingress rule, which is already correct). Require `--confirm-cluster` when the
  change withdraws capacity.

### B6. Race when creating the API-key lock file — **Low**

- **Evidence:** `api_key_cli.py:70-71`: `if not lock_path.exists():
  os.close(private_file(lock_path))`, and `private_file` uses `O_EXCL`. Two concurrent
  first runs: the loser fails with "Cannot reserve private key output".
- **Recommendation:** Open lock files with `O_CREAT | O_RDWR | O_NOFOLLOW` (no
  `O_EXCL`), as `browser_sessions` already does.

### B7. Minor issues

- `assert` is used for control flow in production code (`provider.py:122`,
  `resource_cli.py:105`, `api_key_cli.py:187`). It is stripped under `python -O`. Raise
  `ContractError` instead.
- The interactive Keycloak deployment chooser uses numbers (`cli.py:535-541`), which
  conflicts with the stated "simple complete lists, no numbering" convention.
- `resource_cli.py:178`: `import sys` inside a function.

### B8. Gaps against kubectl conventions — **Medium**

The CLI is meant to feel like `kubectl` for people testing by hand. These gaps break
that expectation (all confirmed with `--help` or the source):

- **`-o` is accepted but ignored.** `ag list clusters`, `ag list organization-members`
  and `ag patch …` accept `-o text` but always print JSON (`resource_cli.py:138`, `:142`,
  `:181`). kubectl users expect a table by default and `-o json`/`-o yaml` on request.
- **Output formats are limited.** Only `text|json` is offered. kubectl users rely on
  `-o yaml`, `-o name` (for piping into another command) and `-o wide`. `-o yaml` and
  `-o name` are cheap to add once rendering goes through one function (A6).
- **Text output differs by command.** Catalog reads print aligned tables
  (`catalog_cli.print_catalog`), API-key commands print `key: value` lines
  (`api_key_cli.emit`), and realm/user/group commands print prose (`cli.show`).
  Recommendation: one table renderer for `get`/`list`, and one consistent
  preview/result block for mutating commands.
- **Every failure exits with status 1.** Scripts and CI can't tell "not found" from
  "denied" from "invalid input" without parsing stderr. With A2 in place, map error
  types to a few documented exit codes, and keep 1 as the generic fallback.
- **Help text is copied from other resources** (B2: organizations described as "model
  ID"), and **read commands carry write flags** (B1).
- **No shell completion.** `argcomplete` (or a generated bash/zsh script) would make
  resource names and the many flags discoverable, much as `kubectl completion` does.
- **Option precedence isn't stated in one place.** kubectl's order is flag, then
  environment variable, then kubeconfig, then default. Here each command family resolves
  `--context`/`--cluster`/configuration differently (A1). Document one precedence order
  and implement it once.

---

## 5. Testing findings

### T1. The fakes mirror the implementation, with no external contract — **High**

- **Evidence:** The tests are written against hand-built fakes (`test_realms.Server`,
  `test_users.UserServer`, `test_subscriptions.ProviderServer`, plus many ad-hoc mocks).
  Their request and response shapes were written by the same author as the client, and
  nothing ties them to the CPA protobufs, the MaaS OpenAPI or the Keycloak admin API.
- **Impact:** When the product contract changes, every test still passes. The suite
  shows the tool agrees with itself, not with AI Grid.
- **Recommendation:**
  1. Vendor or pin the CPA `.proto` (or generated JSON schema) and the MaaS OpenAPI, and
     validate fake requests and responses against them.
  2. Add a small **live contract smoke** suite (`@pytest.mark.requires_capability`) that
     runs read-only list/get calls against a real environment in a nightly Jenkins job.

### T2. No `conftest.py`; test modules import each other — **Medium**

- **Evidence:** `test_users.py` does `from test_realms import Server`, and
  `test_subscriptions.py`, `test_groups.py`, `test_organizations.py` and
  `test_identity_contract.py` import from `test_realms` and `test_users`. There is no
  `conftest.py` anywhere.
- **Impact:** This depends on pytest's default `prepend` import mode and on file
  names, and breaks under `--import-mode=importlib` or a reorganization. It also goes
  against `AGENTS.md` ("keep fixture composition in `conftest.py`").
- **Recommendation:** Move the fakes to `tests/support/fakes.py` (or `tests/unit/conftest.py`
  fixtures) and import them from there.

### T3. Tests are coupled to wording and internals — **Medium**

- **Evidence:** 131 `pytest.raises(..., match="…prose…")` assertions, and heavy
  monkeypatching of module internals (55 in `test_api_keys.py` alone, including
  `tenant_auth.importlib`, `tenant_auth.httpx.Client` and `builtins.input`).
- **Impact:** Rewording a message or moving a function breaks dozens of tests, which
  discourages the refactors this review recommends.
- **Recommendation:** After A2, assert on the error type and fields. Inject
  dependencies (transport, clock, prompt function) through parameters instead of
  monkeypatching module attributes.

### T4. A large share of tests protect dead code — **Medium**

- **Evidence:** `test_organizations.py` (325 lines), most of `test_identity_contract.py`
  (436 lines), and the `apply_legacy_realm` and `realm_only=False` cases in
  `test_realms.py` and `test_users.py`.
- **Recommendation:** Delete them together with A4.

### T5. CI gaps — **Low**

- No coverage measurement (it would have exposed A4 immediately). Add `pytest-cov` with a
  report and no hard gate at first.
- No `pytest-timeout`. The browser and subprocess paths can hang until the 20-minute
  Jenkins timeout.
- `Jenkinsfile` has no `ag logout --all` / browser cleanup step in `post`. That isn't
  needed while CI is offline, but it will be once live stages exist.

---

## 6. Documentation findings

### D1. Too much text, heavily duplicated — **Medium**

- **Evidence:**
  - The 314-line `README.md` repeats most of the content of
    `docs/{organizations,subscriptions,api-keys,models,...}.md`.
  - `AGENTS.md` (143 dense lines) restates the same policies a third time.
  - About 13 "does not establish / not verified" caveats are repeated across the docs.
  - The docs total 2,100 lines plus 50 generated pages.
- **Impact:** The docs are hard to keep consistent, and a newcomer can't find the
  5-minute path, or tell which parts of the framework are current and which are legacy.
- **Recommendation:** Cut the README to about 80 lines: purpose and current phase
  (utility framework; product tests come later), install, configure, run checks, five headline
  commands, and links. Keep each policy in exactly one place and link to it everywhere
  else.

### D2. Dated research and change logs live in `docs/` — **Low**

- **Evidence:** `docs/metrics-api-research.md` ("Source inspection on 2026-11-08 …") and
  `docs/security-contract-update.md` ("Security contract update: November 6, 2026 …").
- **Recommendation:** Move them to `../ai-grid-work-notes`, or turn them into ADRs under
  `docs/adr/`. Keep `docs/` describing current behavior only.

### D3. The generated CLI reference reproduces CLI defects — **Low**

- **Evidence:** B1 and B2 appear unchanged in `docs/cli/ag-list-realms.md` and
  `docs/cli/ag-list-organizations.md`. The "review behavior" step in
  `docs/cli-maintenance.md` didn't catch them.
  `cli_reference_data.py` holds 651 lines of prose as Python literals.
- **Recommendation:** Keep generating the options tables from the parser. Move the
  hand-written descriptions and examples into Markdown templates (or front matter) so
  they get normal prose review. Add the B1 parser test.

### D4. Legacy concepts still surface in user-facing docs — **Low**

- **Evidence:**
  - README: "The old `create realm --connect-to-grid` workflow is replaced …", "Complete
    legacy connections remain supported through contract detection", "Claims-only flag
    compatibility".
  - `tests/README.md`: "Legacy combined fixtures are explicitly retained …".
- **Recommendation:** Remove these together with A4. Record the migration once in an ADR.

### D5. `AGENTS.md` mixes durable policy with a running decision log — **Low**

- **Recommendation:** Keep `AGENTS.md` short: purpose, API boundary, validation rules,
  and where things live. Move the "User decisions" section to `docs/decisions.md` (an
  ADR-style log with dates), so superseded decisions are visible as such instead of
  being rewritten in place.

---

## 7. What is good (keep it)

- **Secret hygiene:** credentials are referenced only through environment-variable names,
  the audit `safe_argv` uses an allowlist, URL userinfo is stripped, and env-var
  values are redacted (`audit.py`). Files use `0600`/`0700` with `O_NOFOLLOW`/`O_EXCL`,
  and the one-time key is written before any further network call (`api_keys.mint`).
- **Destructive safety:** preview by default, exact-target confirmation, version-locked
  deletes and readback after writes (`subscriptions.remove_subscription`,
  `patching.verify_patch`).
- **Honest outcomes:** results say "catalog saved" or "live reconciliation not verified"
  instead of claiming convergence.
- **TLS:** verification is on by default, contexts with `insecure-skip-tls-verify` are
  refused, and `--insecure` prints an explicit warning.
- **Inference transport** (`inference.py`): bounded SSE parsing, no retries on billable
  calls, and helpful TLS/DNS classification.
- **Tooling:** strict mypy, ruff, a frozen `uv.lock`, and a CLI-reference freshness gate.

These should survive the refactors unchanged.

---

## 8. Prioritized remediation plan

| Phase | Items | Rough effort | Outcome |
| --- | --- | --- | --- |
| **0 — Stabilize** | S1 (commit), A4 + T4 + D4 (delete dead code and tests), B1, B2, B3 (`--debug`, narrow the catch-all), B6, B8 (honor `-o`) | 1–2 days | About 2k fewer lines, honest help output, debuggable failures |
| **1 — Framework foundation** | A2 (error hierarchy), A3 (raw response level), A1 (typed targets and factories), T2 (`tests/support` + `conftest.py` for the unit suite), A11 (run ID and inventory) | 4–6 days | Future pytest fixtures can build provider/tenant/gateway clients and assert status and headers without going through the CLI |
| **2 — Simplify** | A5 (replace the daemon), A6 (command registry, generated replay and audit allowlist, shared confirm helper), A7 (policy module), A8 (trim client-side validation), A10, B5 | 1–2 weeks, incremental | Smaller CLI that is easier to change |
| **3 — Contracts and CI** | T1 (schema-validated fakes and a nightly live smoke), T5 (coverage, timeouts, browser cleanup), A12, D1–D3, D5 | ongoing | Drift detection and leaner docs |

Rule while phases 0–1 are in progress: new utilities should use the typed targets,
error types and shared preview/confirm helper, not copy the current `cli.py` patterns.

---

## 9. Follow-on: reviewer response to `review-by-sol.md` (2026-11-08)

I checked each disposition in [the response](review-by-sol.md) against the code,
not only against its text. Labels used below:

- **Agree:** the response is right and the finding is closed.
- **Concede:** my original finding or recommendation was wrong or overstated.
- **Hold:** the finding stays open, with a narrower recommendation.

The response log at the end of this file reflects these outcomes.

### 9.1 Verification snapshot — the tree changed during this check

The response's validation section (724 passed, ruff/mypy clean, reference fresh)
describes the tree at about 16:11. While I was checking, around 17:29, the working
tree was being edited:

- `automation.py` was deleted.
- `--payload`/`--input-schema` were replaced by a kubectl-style `-f/--filename`
  (`resource_files.py`).
- `cli.py` was rewritten.

The state at the time of this follow-on:

| Check | Result |
| --- | --- |
| `pytest tests/unit --import-mode=importlib` | 726 passed, run before `automation.py` was removed |
| `pytest tests/unit`, the Jenkins command | **2 collection errors.** `test_automation.py` and `test_cli_reference.py` still import `ai_grid_e2e.automation` |
| `ruff check` | **1 error,** E501 at `resource_files.py:145` |
| `mypy` | **2 errors,** a `construct_mapping` override at `resource_files.py:89` |
| `cli_reference --check` | **Stale:** 51 pages |
| `AGENTS.md`, `docs/automation.md` | Still describe `--payload`/`--input-schema` |

This looks like work in progress, not a regression in the response. It does,
however, show the problem behind **S1**: a ~10k-line tree with no commits is being
rewritten while it is under review. There is no baseline to diff against or roll
back to. Re-run the full validation after the `-f` change lands, and update
`AGENTS.md`, the automation guide and the reference together.

**Separate gap:** the response validated with `--import-mode=importlib`, but the
Jenkinsfile runs plain `pytest tests/unit`. Put `--import-mode=importlib` in
`[tool.pytest.ini_options].addopts` so local runs, the response's checks and CI
use the same mode.

### 9.2 Per-finding verdicts

| ID | Response | My verdict | Evidence / remaining action |
| --- | --- | --- | --- |
| S1 | Rebutted for this task | **Agree** that a bulk commit was not this task's job. **Hold** as a repository risk. | §9.1 shows the risk happening. Recommend the user commits a baseline now, before the `-f` migration finishes. This is the user's call, not an agent's. |
| A1 | Partial; full rewrite declined | **Concede** the overstatement. **Hold** at Medium. | `Provider(http, token)` and `TenantAPI(http, origin)` already take injected clients; I was wrong that a Namespace is needed to *construct* one. What still needs a Namespace is *resolving* an environment into URL/token/CA (`provider_connection(args)`, `keycloak_connection(args)`, `tenant_auth.settings(args)`), and that is what a pytest fixture needs. Narrowed fix: change only those resolvers to accept `(environment, overrides)`, incrementally per command family. No new target dataclass layer is required. |
| A2 | Partial | **Agree** with the direction. **Hold,** with a new naming issue. | `errors.py` has the hierarchy (`ConfigError`, `ValidationError`, `HttpStatusError`, …). But about 37 modules, including provider, tenant, inference and usage, now import `AgError as KeycloakError`. About 420 `raise KeycloakError` sites remain against 79 typed raises. The alias carries the misleading name into non-Keycloak code. Fix: mechanically rename it to `AgError` everywhere, keep `KeycloakError` only as a deprecated export in `keycloak/transport.py`, and migrate categories as code is touched. |
| A3 | Fixed | **Agree,** closed. | `ApiResponse` plus `Provider.request_raw` and `TenantAPI.request_raw` keep status, product code and safe headers. A separate raw monitoring reader can wait until a usage test needs it. |
| A4 | Fixed; deletion partly declined | **Agree,** closed. Low residue. | `keycloak/organizations.py` is gone from the package. Historical builders now live in `tests/support/legacy_*.py` (about 1,400 lines) as documented migration fixtures, which is acceptable. Keeping Keycloak dependency reads in realm removal is justified. Residue: the `connect_to_grid` default and its summary branch remain in `cli.py` (`:293`, `:390`, `:487`) and can no longer be reached from the parser. Delete them in passing. |
| A5 | Rebutted replacement; bounds added | **Concede** the replacement. **Agree,** closed. | I had missed two points. First, the user asked for a *live* browser per identity, and a persistent profile does not keep a live authenticated page. Second, the profile alternative puts cookies at rest. The added bounds are present: 30-minute idle accept (`browser_sessions.py:627`), a 35-second client lease (`:635`) and `idle_seconds` in the inventory (`:655`). Keep the agreed follow-up: when live Jenkins stages exist, a scoped `ag logout` goes in `post { always }`. |
| A6 | Partial | **Concede** the generic replay, and **agree.** | Replay built from the original argv would lose interactively resolved targets and could replay destructive consent; the response is right. `command_handlers.py` and `rendering.py` cover the dispatch and rendering parts. `cli.py` is still 1,122 lines, which is acceptable for now. |
| A7 | Fixed | **Agree,** closed. | `policy.is_protected`/`protection_scope` are used by realm, user, group, organization and cluster guards. `docs/cli/configuration.md:193` documents `protected:`. Small gap: `examples/environment.example.yaml` has no commented `protected:` example. |
| A8 | Partial; blanket bypass declined | **Concede.** | For pytest, negative probes belong on `request_raw`, which now exists. A blanket `--validate=false` would mix business-rule checks with safety and ownership checks. One small gap remains: a manual tester still can't send an invalid value from the CLI. If that need becomes real, add a narrow `ag raw provider SERVICE/PROCEDURE -f body.json` (provider credentials, audited, no safety bypass) instead of a flag on every command. Not needed now. |
| A9 | Partial | **Agree,** closed for this phase. | Typing evolving CPA resources without an authoritative schema would drop fields. Revisit together with T1. |
| A10 | Rebutted | **Concede.** | The protocols really do differ (offset without totals, size/total, time/cursor). A single "strictest" loop was the wrong recommendation. Withdrawn. |
| A11 | Rebutted automatic per-command ID | **Concede** the default. **Hold** the opt-in form, deferred. | Generating a new run ID for each command would make multi-command manual onboarding look like foreign resources; my default was wrong. Revised: `AG_RUN_ID` is **opt-in**. When unset, today's behavior applies. When Jenkins or a fixture sets it, it goes into the marker and the inventory. This is deferred to the scenario phase, and the response already agrees that current helpers must not be described as providing run-isolated teardown. |
| A12 | Partial | **Agree,** keep open. | `ReadOnlyKeycloak` (`transport.py:162`) rejects non-GET calls before transport, which removes the class of bug I described. The credential is still master admin. Close when the limited service account is provisioned and the fallback is removed for subscriptions. |
| B1 | Fixed | **Agree,** verified. | `ag list realms` and `ag list users --help` no longer show `--apply`, `--confirm-*` or `--allow-unmanaged`. `ag patch model` no longer shows `--confirm-cluster`. |
| B2 | Fixed | **Agree,** verified. | `ag list organizations --help` shows no tenant session or identity options. |
| B3 | Fixed | **Agree,** verified. | The catch-all is gone. A neutral message plus `--debug`/`AG_DEBUG=1` frames (`cli.py:1030-1036`) is the right trade-off against leaking secrets. |
| B4 | Fixed | **Agree.** | Classified `oc` failures and allowlisted key paths, without echoing stderr. |
| B5 | Fixed | **Agree.** | Checks are now scoped to the cluster's own placements, and the hub and last-ingress protections are kept. |
| B6 | Fixed | **Agree,** verified. | `private_files.locked_file` uses `flock`. The remaining `O_EXCL` in `api_keys.py:24` creates the one-time secret file exclusively, which is correct. |
| B7 | Fixed | **Agree.** | The cited asserts are gone. Two narrowing asserts remain (`browser_sessions.py:510`, `keycloak/users.py:406`). They are harmless type narrowing, with no action needed. |
| B8 | Partial | **Agree** with the deferral. Low residue. | `-o` is honored, and option precedence is documented. The in-progress `-f/--filename` move is a good kubectl alignment. Of the declined items, I still recommend `-o name` and `-o yaml` later: they are cheap and are what manual users pipe (`ag list models --as provider -o name`). Completion and `wide` are optional. |
| T1 | Gap explicit; deferred | **Agree.** | My review did not claim offline tests prove compatibility; it said they can't. We agree. The gap stays open until there is a versioned CPA/MaaS schema and a live smoke stage with credentials. |
| T2 | Fixed | **Agree,** with one CI caveat. | `tests/support/fakes.py` and `tests/unit/conftest.py` exist, and tests no longer import each other. Align the import mode in `pyproject.toml` (§9.1). |
| T3 | Partial | **Agree.** | New tests assert structured fields. Rewriting the existing message assertions would be churn. |
| T4 | Partial | **Agree.** | This follows from the A4 decision. |
| T5 | Rebutted for offline CI | **Agree.** | The current stages are offline. Add coverage, timeouts and scoped logout when live stages arrive. |
| D1 | Rebutted 80-line target | **Concede.** | The user explicitly asked for an end-to-end README walkthrough (now 341 lines). That decision overrides my size target. Withdrawn. |
| D2 | Fixed | **Agree.** | The dated investigations are under `docs/adr/`, with forwarding stubs. |
| D3 | Fixed | **Agree.** | The templates live in `reference_templates/`. The reference is stale only because of the in-flight `-f` change (§9.1). |
| D4 | Partial | **Agree.** | Historical observations are labeled as history. |
| D5 | Rebutted relocation | **Concede.** | The user asked for decisions to be recorded in `AGENTS.md`. Keep the replace-don't-append rule. |

### 9.3 Net position after the response

- **Closed (19):** A3, A4, A5, A6, A7, A9, B1–B8, T2–T5 (T5 for the offline stage),
  and D2–D4.
- **Withdrawn, because my recommendation was wrong (5):** A8 (blanket
  `--validate`), A10, D1 (size target), D5, and the defaults in A11.
- **Still open (6):**
  1. **S1:** commit a baseline. This is the most urgent item, given §9.1.
  2. **A2:** rename the `KeycloakError` alias to `AgError`. This is mechanical.
  3. **A1:** narrow the environment resolvers to `(environment, overrides)`.
  4. **A12:** move subscription discovery to a limited service account.
  5. **A11:** opt-in `AG_RUN_ID`, in the scenario phase.
  6. **T1:** a schema and live smoke stage, in the scenario phase.
- **Housekeeping from this pass:**
  - Finish the `-f` migration so tests, ruff, mypy, the reference, `AGENTS.md` and the
    automation guide agree.
  - Pin `--import-mode=importlib` in `pyproject.toml`.
  - Remove the dead `connect_to_grid` branch.
  - Add a commented `protected:` example.

Overall, the response is well reasoned and backed by real changes. Most of my
concessions come from user decisions I hadn't weighted enough: live browser
sessions, the README walkthrough, and decisions kept in `AGENTS.md`. They also come
from protocol differences that I had flattened (pagination, run IDs). The framework
is now in a reasonable state for its three consumers. The main remaining risk is
process, the uncommitted and moving tree, not design.

---

## 10. Second follow-on: Sol's response to §9 (2026-11-08)

### 10.1 Verification

I re-ran the checks on the finished resource-file (`-f`) migration.

| Check | Result |
| --- | --- |
| `pytest tests/unit` (plain Jenkins command; importlib mode now set in `addopts`) | **747 passed** |
| `ruff check`, `ruff format --check` | Pass, 224 files |
| `mypy` (strict) | Pass, 53 source files |
| `cli_reference --check` | 0 changes |

Every §9 housekeeping claim checked out against the code:

| Item | Verified state |
| --- | --- |
| A2 | `KeycloakError` now exists only as the alias `KeycloakError = AgError` in `keycloak/transport.py:14`. No production module uses the old name. |
| A1 (provider) | `provider_access.py` has `ProviderOverrides`, `resolve_provider(environment, overrides)` and `open_provider(environment, target)`. It does not import argparse or `cli`. `provider_cli.provider_connection(args)` is now a thin adapter. |
| A4 | The `connect_to_grid` CLI default and summary branch are gone. `keycloak/realm.py` still has the option, but only to reject it with a pointer to `ag create organization` (`realm.py:429`). That is fine as a guard. |
| A7 | The example config has commented `protected:` entries. |
| T2 | `--import-mode=importlib` is in `pyproject.toml` `addopts`, so CI and local runs match. |
| `-f` design | `docs/resource-files.md:68` says these documents are not Kubernetes CRDs. Consent, identity and connection settings stay out of the file, which is the right split. |

I agree with the response. The remaining open items are the same ones the
response lists: S1, A1 (directory and tenant families), A12, and A11/T1 in the
scenario phase.

### 10.2 New finding

#### P1. Configured protections apply only when code goes through the CLI loader — **Medium (safety)**

- **Evidence:**
  - Protection additions live in a `ContextVar` (`policy.active`).
  - Only `configuration.load_environment(args)` sets it (`configuration.py:241-244`), and
    that function takes an argparse Namespace.
  - `Environment.load(path, context)` parses `protected:` into `env.protected` but never
    activates it.
  - Repro, using the example config plus `protected: {realms: [production-company]}`:

    ```python
    env = Environment.load(path, None)
    env.protected  # {'realms': ('production-company',)}
    is_protected("realm", "production-company")  # False
    ```

- **Impact:** The library path that later pytest fixtures and Python helpers will use
  goes through `Environment.load` plus `resolve_provider`/`open_provider`, which A1
  now encourages. Realm, group, user, removal and cluster guards (`keycloak/realm.py:58`,
  `removal.py:107`, `resource_cli.py:93`, …) then enforce only the built-in defaults.
  The environment's own protected list is silently ignored. The CLI is unaffected.
  It is the same environment file and the same helpers, with different safety
  depending on the caller.
- **Recommendation:** Pick one of these:
  - Have guard call sites take the environment's protections explicitly. For example,
    the plan dataclasses get a `protected` field, filled by the resolver.
  - Or have the library factories (`open_provider`, the coming directory and tenant
    equivalents) enter `protection_scope(environment.protected)` themselves.

  Either way, add a regression test that loads an environment through
  `Environment.load` (not argparse) and expects a configured name to be refused.
  Do not rely on the CLI to activate a safety policy.

### 10.3 Minor

- `tests/unit/test_automation.py` now tests resource files and checks that the payload
  options are *absent*. Rename it, for example to `test_resource_files.py`, so the name
  matches what it covers.
- A1 remaining: `configuration.load_environment` still takes a Namespace. When the
  directory and tenant families migrate, expose
  `load_environment(path, context) -> Environment` as the library entry point and keep
  the Namespace version as a CLI adapter. P1 can be fixed in that same function.

### 10.4 Advice on next steps

1. **S1, commit a baseline now.** The tree is green (747 tests, lint, types and the
   reference all pass) and the design has settled after the `-f` migration. This is
   the cheapest moment to get history. It is the user's decision.
2. **Fix P1** before any pytest fixture or Jenkins helper calls the library directly.
3. **Finish A1** for the directory and tenant families, following the `provider_access`
   pattern. It is the template that works.
4. **Defer** A12, A11 and T1 to the start of the scenario phase, as already agreed.

---

## 11. Third pass: Python code quality after the access-layer refactor (2026-11-09)

**Scope:** code smells, reuse and duplication, separation of concerns, and
verbosity. I re-read the new `*_access.py` modules, the CLI adapters, the renderers,
the inference path and the new `testing/` package. Line numbers refer to the tree on
2026-11-09.

**Baseline:**

- `pytest tests/unit`: **777 passed**.
- ruff: clean.
- strict mypy: clean, 61 files.
- Reference check: 0 changes.

The §10 items (P1, A1, the test rename) are fixed and verified.

**What is good now:**

- Frozen override dataclasses.
- A pure `environment.load_environment(path, context)`.
- Every factory scopes the environment's protections.
- `testing/resources.py` reuses `api_keys.mint`/`revoke` instead of shelling out to `ag`.
- `test_library_access.py` exercises the real guards from the library path.

These are the right foundations. The findings below are about the next layer of
cleanliness, not about correctness.

### Q1. The three access modules copy the same connection skeleton — **Medium**

- **Evidence:** `provider_access.open_provider` and `directory_access.open_directory`
  repeat the same steps, almost line for line:
  1. Enter `protection_scope(environment.protected)` (`provider_access.py:83-84`,
     `directory_access.py:185-186`). Tenant does the same through
     `config["protections"]` (`tenant_access.py:148-149`).
  2. Find the cluster by context and raise on ambiguity (`provider_access.py:87-91`,
     `directory_access.py:110-115`).
  3. Run `discovery.discover_url(...)` and compare it with an explicit URL
     (`provider_access.py:108-116`, `directory_access.py:191-201`).
  4. Call `ssl.create_default_context(cafile=...)` with the same `except` and message.
  5. Build `httpx.Client(base_url=url + "/", verify=..., timeout=30, follow_redirects=False)`.

  The TLS and client construction appears **6 times** in total: `provider_access.py:128`,
  `directory_access.py:221`, `tenant_auth.py:162`, `query_cli.py:84`,
  `testing/resources.py:155` and `environment.py:272`.
- **Smell this hides:** the copies have already drifted. Inference and the test client
  set `trust_env=False`; the provider, directory and tenant clients do not. So
  `HTTPS_PROXY` and `SSL_CERT_FILE` from the environment apply to admin calls but not
  to inference. Whether or not that is intended, one place should decide it.
- **Recommendation:** Add a small `connections.py`, roughly 40 lines:
  - `tls_context(ca_file, *, insecure=False, label)`
  - `http_client(base_url, verify, *, timeout=30) -> httpx.Client`, which owns the
    `trust_env` and redirect policy
  - `cluster_for_context(environment, context)`
  - `verify_route(context, namespace, route, kubeconfig, expected_url) -> str`

  Each `open_*` then reads as five calls. This saves about 80 lines, and TLS policy
  lives in one place.

### Q2. "Overrides" doubles as the resolved target, and defaults are re-applied after resolution — **Medium**

- **Evidence:**
  - `resolve_provider` returns `ProviderOverrides`, and `resolve_directory` returns
    `DirectoryOverrides`. Every field stays `str | None` even after resolution, so
    the consumers default again:
    - `"maas-db"` appears 6 times and `"keycloak"` several times in
      `directory_access.py` (`:121`, `:158`, `:194`, `:204`).
    - `"AI_GRID_PROVIDER_TOKEN"` appears 3 times (`provider_access.py:72`, `:119`,
      `:121`).
  - `resolve_tenant` returns an untyped `dict[str, Any]` (`tenant_access.py:48`).
  - `open_directory` yields a `(client, warnings)` tuple, while the other factories
    yield a bare client.
- **Impact:** The type does not say whether a value has been resolved, so every reader
  defensively re-defaults. Tenant callers, including pytest fixtures, get no type
  help at all. The three factories have three different shapes.
- **Recommendation:** Keep `*Overrides` as the input (all optional). Have `resolve_*`
  return a `*Target` whose required fields are non-optional (`namespace: str`,
  `route: str`, `token_env: str`). Defaults then live once, in the resolver.
  Make `TenantTarget` a dataclass instead of a dict. Put directory warnings on the
  target or the client (`kc.warnings`), or emit them as audit events, so all three
  `open_*` functions yield just the client.

### Q3. The library layer still speaks CLI — **Medium**

- **Evidence:**
  - About 59 error strings in library modules name CLI flags. For example,
    `"--cluster requires an environment…"` (`provider_access.py:49`),
    `"--provider-url differs…"` (`:114`), and
    `"…or use --interactive"` (`directory_access.py:99`).
  - CLI modes have leaked into library signatures:
    - `resolve_tenant(..., management, manual_login, password_supplied, environment_scope, read_routes)`
      (`tenant_access.py:39-48`) has five keyword switches that only the CLI uses.
    - `resolve_directory(..., stack, choose=, missing=)`: the resolver opens cluster
      connections and takes prompt callbacks.
    - `open_directory(..., resolved=, credential_loader=)`.
    - `ProviderOverrides.connected_context` and `original_kubeconfig`, which the source
      itself describes as "CLI subscription setup" (`provider_access.py:33-35`).
- **Impact:** A pytest user sees `--provider-url` in a failure from
  `open_provider(env, ProviderOverrides(url=...))`. The library signatures also carry
  CLI flow concepts that a fixture never needs, which makes them harder to learn and
  easy to misuse.
- **Recommendation:**
  - **Errors:** name configuration fields (`provider.url`, `keycloak.context`) and put
    a field name on `ConfigError` (`field="provider.url"`). The CLI adapter maps fields
    to flags when it prints, so the error appears as "…(`--provider-url`)".
  - **Resolvers:** keep them pure, with no `ExitStack` and no cluster connections, and
    do the opening in `open_*`.
  - **CLI-only modes:** move them into the CLI adapters. The interactive chooser
    becomes "catch `AmbiguousTarget(targets)`, prompt, then call `resolve` again with
    the choice". That is the pattern `resolve_provider_target` already uses with
    `ConfigError` (`provider_cli.py:63-80`), so no callbacks are needed.

### Q4. CLI adapters still resolve twice, through a mutated Namespace — **Medium**

- **Evidence:**
  1. `provider_cli.resolve_provider_target(args)` resolves, writes the result back into
     `args.provider_*`, then sets `args.context = None` and `args.original_kubeconfig`
     (`provider_cli.py:81-90`).
  2. Later, `provider_connection(args)` rebuilds `ProviderOverrides` from those mutated
     fields and resolves again (`:25-36`).

  `connected_context` and `original_kubeconfig` exist only to make the second pass
  behave. The directory path follows the same shape (`cli.py:405`, `:518-519`).
- **Recommendation:** Resolve once per command and keep the **target object**, for
  example `target = resolve_provider(env, overrides_from(args))`. Pass it to
  `open_provider(env, target)` and to audit/replay. Then `args` is read-only after
  parsing, and the two leaked fields go away. Each adapter becomes about 10 lines:
  `overrides_from(args)` plus an interactive retry.

### Q5. `cli.py` is still the hub that domain CLIs import from — **Medium**

- **Evidence:**
  - `directory_cli`, `model_cli`, `subscription_cli` and `provider_cli` import
    `prompt`, `ask`, `show`, `confirm_removal`, `keycloak_connection` and
    `resolve_target` from `ai_grid_e2e.cli`.
  - `cli.py` imports their argument builders back. The result is 16 function-level
    imports in `cli.py` (39 in the package) to break the cycle.
  - `tenant_access.open_tenant` also imports `tenant_auth` inside the function
    (`tenant_access.py:158`).
- **Recommendation:**
  - Move the shared CLI helpers (`prompt`, `ask`, `confirm_removal`, `show`) to a
    `cli_support.py` that imports nothing from the command modules.
  - Move `keycloak_connection` and `resolve_target` into `directory_cli`.
  - `cli.py` keeps only the parser assembly and `main`.
  - Imports become top-level, and a ruff/import-linter rule can enforce
    "`*_access`, domain and `keycloak/*` never import `*_cli` or `cli`".

### Q6. Five hand-written renderers — **Low-Medium**

- **Evidence:** `cli.show` (`cli.py:428`, about 70 lines of `if summary.get(...)` key
  probing), `rendering.render`, `tenant_model_cli.print_models`,
  `tenant_subscription_cli.print_subscriptions` and `catalog_cli.print_catalog`. Each
  one repeats the same steps: the JSON branch, the empty message, column widths, and
  flattening newlines.
- **A separation-of-concerns problem inside this:** `print_subscriptions` normalizes the
  portal and API field names (`modelRefs` vs `model_refs`, `tokenRateLimits` vs
  `token_rate_limits`, `name` vs `subscription_id_header`) **inside the printer**
  (`tenant_subscription_cli.py:36-45`). A pytest caller of `TenantAPI` gets the
  un-normalized shape, so only the CLI sees one consistent model.
- **Recommendation:**
  - Use one `rendering.table(rows, headers, *, empty)` helper, with per-resource column
    functions (`columns = [("MODEL", lambda m: m["id"]), ...]`).
  - Replace `show()` with per-summary-type `columns` or `fields` declarations.
  - Move portal/API normalization into `tenant.py`, so the library returns one shape.

### Q7. Private-file helpers are scattered and paths depend on the working directory — **Low-Medium**

- **Evidence:**
  - The helpers are split across modules: `api_keys.private_file`,
    `private_files.locked_file`, and `browser_sessions.private_directory`/`write_private`.
    `testing/resources.py` imports from `browser_sessions` only to get
    `private_directory` and `write_private`, which is the wrong dependency direction.
  - `.state` and `.secrets` paths are hard-coded relative to the working directory in
    four places: `api_key_cli.py:31`, `:180`, `organization_cli.py:30`, and
    `testing/resources.py:39-44`. Running `ag` or pytest from another directory writes
    ownership inventories somewhere else, and cleanup then cannot find them.
- **Recommendation:**
  - Consolidate `private_directory`, `private_file`, `write_private` and `locked_file`
    into `private_files.py`.
  - Add `state_root()`/`secrets_root()` that resolve from `AG_STATE_DIR` or the
    environment file's directory, defaulting to today's behavior.

### Q8. Inference request validation lives in the CLI — **Low**

- **Evidence:** `query_cli.py:66-80` validates the body: a non-empty `messages` array,
  the model matching the command, and `stream` being a bool.
  `testing/resources.query_model` builds its own body and skips those checks.
- **Recommendation:** Add `inference.build_chat_request(model, body=None, *, stream=False)`
  in the library. `query_cli` and the test helper both call it.

### Q9. Discovery helpers live under `keycloak/` but serve every family — **Low**

- **Evidence:**
  - Provider and tenant access import `ai_grid_e2e.keycloak.discovery` (`oc`,
    `discover_url`) and `keycloak.transport.base_url`.
  - `resolve_tenant` parses HTTPRoutes inline (`tenant_access.py:103-125`).
- **Recommendation:**
  - Move `oc`, `discover_url`, the HTTPRoute host lookup and `base_url` to a neutral
    `cluster_discovery.py`, with re-exports in `keycloak.discovery` for compatibility.
  - Keep `resolve_tenant` to resolution only.

### Q10. Verbosity — **Low; mostly fine**

- Docstrings are short and purposeful. The main verbosity is structural (Q1, Q2, Q6),
  not stylistic.
- `resolve_tenant` (110 lines) and `resolve_directory` (85 lines) are the long
  functions. They shrink naturally once Q3 moves the CLI modes out and Q9 moves the
  route parsing out.
- `testing/resources.OwnedTestKey` adds a second ownership layer (run receipt) next to
  `KeyInventory`. That is fine while API keys are the only run-owned resource. Do not
  generalize it until a second resource needs it.

### 11.1 Suggested order

| Order | Items | Why |
| --- | --- | --- |
| 1 | Q2 + Q3 + Q4 together | Finishes the library boundary. Typed targets, pure resolvers, CLI vocabulary only in adapters, and resolve once. This is the API pytest fixtures will depend on, so it is cheapest to settle before the fixtures exist. |
| 2 | Q1 | Mechanical once Q2 exists. Removes the drift risk in TLS/proxy policy. |
| 3 | Q5 | Breaks the import cycles. Add an import-boundary rule so the layering stays enforced. |
| 4 | Q6, Q7 | Consistency for manual users, and correct state paths regardless of the working directory. |
| 5 | Q8, Q9 | Small moves. Do them when touching those files. |

Rough total: 2–3 focused days, mostly deletion and moves. None of this changes CLI
behavior, and the existing 777 tests plus `test_library_access.py` should keep
passing throughout.

---

## 12. Fourth pass: Sol's complete reassessment (2026-11-09)

I verified [Sol's reassessment](review-by-sol.md#complete-reassessment-including-opus-section-11-2026-11-09)
against the code. I judged it, as before, against the three consumers:

1. manual kubectl-like CLI use;
2. unattended Jenkins runs;
3. pytest reuse of the same functions.

### 12.1 Verification

| Check | Result |
| --- | --- |
| `pytest tests/unit` | **788 passed.** The response reports 86% coverage. `pytest-cov` and `pytest-timeout` (600 s) are now in `pyproject.toml`, and Jenkins publishes coverage XML. |
| ruff lint and format | Pass, 245 files |
| strict mypy | Pass, 66 source files |
| `cli_reference --check` | 0 changes |
| Q1 | `connections.py` (47 lines) owns `tls_context`, `http_client` and `cluster_for_context`. `ssl.create_default_context` and `httpx.Client(` now appear **only** in `connections.py`. |
| Q2 | `ProviderTarget` has non-optional `namespace`, `route` and `token_env`. `DirectoryTarget` sets its defaults once (`directory_access.py:43-50`). `TenantTarget` is a `TypedDict`. Re-defaulting is gone. |
| Q3 | Access errors use config field names (`provider.cluster`, `provider.url`, `keycloak.target`) with `field=`. `resolve_tenant` keeps only `read_routes`. Directory prompts became `DirectorySelectionRequired(targets)`. |
| Q4 | `resolve_provider_target` stores `args.provider_target`. `provider_connection` reuses it, and `open_provider` skips resolution when given a target. `connected_context` and `original_kubeconfig` are gone from the library dataclass. |
| Q5 | `cli.py` is down from 1,122 to **270 lines**. The extracted code lives in `cli_support.py`, `realm_cli.py` and `directory_cli.py`. Only `cli_reference.py` imports `cli`. `tests/unit/test_framework_boundaries.py` enforces the layering with an AST check. Function-level imports fell from 39 to 22. |
| Q6 | `rendering.table()` serves the catalog, tenant model and tenant subscription printers. `TenantAPI.subscription_views()` returns the normalized shape and keeps the native responses. |
| Q7 | `private_files.py` holds all the private-file helpers plus `state_root()`/`secrets_root()` (`AG_STATE_DIR`). No copies remain elsewhere. |
| Q8 | `inference.build_chat_request` is used by both `query_cli` and `testing/resources.py`. |
| Q9 | `cluster_discovery.py` (176 lines) holds `oc`, Route/HTTPRoute discovery and URL helpers. |
| A12 | The read-only directory connection refuses the bootstrap admin password fallback and the general admin token, and requires `AI_GRID_DIRECTORY_READ_TOKEN` or an explicit reference (`directory_access.py:135-153`). This is a real improvement over "GET-only facade on an admin credential". |
| A6 (from the original review) | The god-module concern is resolved as a side effect of Q5. |

### 12.2 Verdicts on the remaining disagreements

| ID | Sol's position | My verdict |
| --- | --- | --- |
| Q2 `TenantTarget` as a `TypedDict` | A dataclass would duplicate a representation that the session transport and password adapter already consume | **Agree.** The `TypedDict` gives pytest callers type help, which was the point. |
| Q2/Q6 `(client, warnings)` | Warnings about whether the directory persists are operation evidence; hiding them on the client or only in audit loses them | **Concede.** An explicit result is clearer than my suggestion. |
| Q3 `resolve_directory(..., stack)` | Discovery can create temporary authenticated kubeconfigs whose lifetime the caller must own | **Concede.** Returning a target that points at an expired kubeconfig would be worse. Callers who don't care use `open_directory`, which hides the stack. |
| Q4 Namespace projection | Replay and manual output need resolved values, and resolution now happens once | **Agree** with the outcome. A Low residue is in R2 below. |
| Q6 mutation summaries | Per-resource warnings, dependencies and convergence text shouldn't become generic dumps | **Agree.** |
| Q7 default root still `.state` | Deriving a new root automatically would hide existing receipts and make owned resources look unmanaged | **Agree.** `AG_STATE_DIR` solves the problem for Jenkins and pytest without changing data. |
| A11 | A general run ID needs versioned marker and receipt changes across every inventory type; the smoke run already has exact per-run ownership | **Agree.** This is the right trigger: do it when a second provisioned resource enters a scenario. |
| A2/A9/T1 | There is no authoritative versioned CPA/MaaS schema mapping, so vendoring a `main` snapshot would be false precision | **Agree.** This stays an explicit integration gap. |
| T5 | No global logout, because it would close unrelated work | **Agree.** The scoped teardown plus private recovery receipts is better than my `ag logout --all` suggestion. |
| S1 | A baseline commit would attest to pre-existing work; this is the user's call | **Agree that it is not the agent's call.** See R1: it is now the top item for the user. |

### 12.3 Remaining items

#### R1. S1 is now the largest risk — **High (user decision)**

The tree has gone through four review rounds and three refactors with **no commits**:

- about 11,000 lines of source and about 11,000 lines of tests;
- 49 modules, of which 10 are new since the original review.

Each pass deleted and moved code that cannot be recovered or diffed. Sol is right
not to make an arbitrary bulk commit. The user can make it honestly, though: one
commit labeled as an *unreviewed baseline snapshot of the utilities as of
2026-11-09*, after confirming `git status` shows nothing private. `.config/`,
`.state/`, `.secrets/` and `.logs/` are gitignored. Later changes then get real
diffs and review.

#### R2. CLI adapters pass state through implicit Namespace attributes — **Low**

- **Evidence:**
  - `provider_cli.provider_connection` uses `getattr(args, "provider_environment", None)`
    and `hasattr(args, "provider_target")`, and still builds a `ProviderOverrides` even
    when a cached target exists (`provider_cli.py:20-37`).
  - Four call sites set `args.original_kubeconfig = args.kubeconfig` before resolving
    (`directory_cli.py:118`, `realm_cli.py:260/268/314`). Five replay builders read it.
- **Impact:** None on behavior today. But the hand-off between resolving and connecting
  is an unwritten contract made of attribute names that mypy cannot check.
- **Recommendation:** When these adapters are next touched, use a small
  `CommandContext(environment, provider_target, directory_target, original_kubeconfig)`
  dataclass attached once in `main`. Its typed fields replace the
  `getattr`/`hasattr` look-ups, and the replay builders read from it. Not urgent.

#### R3. Proxy environment variables are now ignored for every client — **Medium (behavior change; confirm intent)**

- **Evidence:**
  - `connections.http_client` sets `trust_env=False` for every client
    (`connections.py:32-40`).
  - Before Q1, only the inference and smoke clients did this. The provider, directory
    and tenant clients honored `HTTPS_PROXY`/`NO_PROXY` and `SSL_CERT_FILE`.
  - The new behavior is documented (`docs/automation.md:104`,
    `docs/cli/configuration.md:175`), but there is no proxy option in configuration.
- **Impact on the consumers:** A Jenkins agent or laptop that can reach the cluster's
  public routes only through a corporate proxy now gets connection errors on provider,
  directory and tenant calls. There is no supported way to set a proxy. `oc` and the
  Chrome login still follow the process proxy, so login and discovery succeed while
  API calls fail. That mismatch is confusing for a manual tester.
- **Recommendation:** Keeping `trust_env=False` is defensible, since it gives
  predictable TLS trust and no silent interception. In that case, add an explicit
  optional `proxy:` (per environment, or per `provider`/`keycloak`/`tenant` section)
  and pass it to `http_client(proxy=...)`. Then the behavior is explicit and still
  possible. If no target network needs a proxy, record that decision in `AGENTS.md`
  instead. Either way, it should be a stated user decision, not a side effect of
  deduplication.

### 12.4 Net position

- **Closed since §11:** Q1, Q2, Q3, Q4, Q5, Q6, Q7, Q8, Q9, Q10, A6 (resolved by Q5),
  and A12's code side.
- **Deferred, with agreed triggers:** A11 (second provisioned resource in a scenario),
  T1/A9 (versioned product schema plus credentials), and A12's deployment side
  (provisioning a limited read account).
- **Declined, and I accept the reasons:** A5, A8, A10, B8 extras, D1, D5, and T4's
  blanket fixture deletion.
- **Open:** R1/S1 (user), R3 (user decision on proxy), and R2 (Low, opportunistic).

**Against the three consumers:**

- **Manual CLI:** Behavior is unchanged and help output is honest. R3 is the one thing
  that could surprise a tester behind a proxy.
- **Jenkins:** CI is now pinned to the same import mode as local runs and has
  coverage, timeouts and a layering check. An opt-in live smoke exists.
- **pytest:** `load_environment` plus `open_provider`/`open_directory`/`open_tenant`
  give typed, protection-scoped clients without argparse. `testing/` already reuses
  the same `mint`/`revoke`/`build_chat_request` as the CLI.

The framework now meets the bar set by the original review. Remaining risk is mostly
process (R1) and one environment decision (R3), not code structure.

---

## 13. Fifth pass: the baseline commit and Sol's §12 response (2026-11-09)

### 13.1 Baseline commit

The user committed `3e2d157` ("Intial commit with most of the utilities in place").
It has 262 files and 33,792 insertions on top of `d963a88`.

| Check | Result |
| --- | --- |
| Private paths | Not tracked. `.config/`, `.state/`, `.secrets/`, `.logs/` and `reports/` are matched by `.gitignore` (lines 212–216), and `git ls-files` lists nothing under them. |
| Secret patterns | `git grep` over `HEAD` found no OpenShift (`sha256~`) tokens, JWTs, private keys, `sk-`/AWS keys, or literal passwords. The only hits are hidden `read -s` prompts in docs and `password_env` references. |
| Hostnames | Only `*.apps.example.com` placeholders. No real cluster hosts. |
| Suite at `HEAD` plus the working tree | `pytest tests/unit`: **788 passed** |
| Uncommitted since the baseline | Only the three review files: `review-by-opus.md`, `review-by-sol.md` and `docs/review-remediation.md` |

**S1 and R1 are closed.** Later changes now get real diffs. As Sol notes, the
baseline is a snapshot, not a claim that every line in it was reviewed or validated
live.

### 13.2 Sol's §12 response

| ID | Sol | My verdict |
| --- | --- | --- |
| R1/S1 | Closed by `3e2d157` | **Agree,** verified above. |
| R2 | Low | Fixed in working tree | Sol | Typed CommandContext carries environment/targets/original kubeconfig; direct callers initialize it too |
| R3 | Medium | Fixed in working tree | Sol | Explicit network proxy/proxy-env/no-proxy across HTTPX and Playwright; hashed session binding and protocol compatibility |

**Corrections to §12.3 R3 (conceded):**

1. **`SSL_CERT_FILE` still applies.** `ssl.create_default_context()` loads OpenSSL's
   default verify paths, which consult `SSL_CERT_FILE`/`SSL_CERT_DIR`
   (`ssl.get_default_verify_paths().openssl_cafile_env == "SSL_CERT_FILE"`).
   `trust_env=False` only stops HTTPX from applying proxy and `.netrc` settings. CA
   trust from the environment is unaffected. The finding is about proxies only.
2. **The browser does not reliably follow shell proxy variables.** I said Chrome login
   "still follow[s] the process proxy". That is not something to assume: Playwright and
   Chrome have their own proxy configuration. The R3 recommendation should therefore
   cover three separately documented network paths:
   - HTTPX clients (provider, directory, tenant with a supplied token, inference);
   - `oc` subprocesses, which follow the process environment;
   - Playwright browser sessions, through the `proxy` launch option.

**R3 recommendation, refined:** add an optional per-environment
`network.proxy: {url, no_proxy}` (or `proxy-env: NAME` so credentials in proxy URLs
stay out of the config).

- `connections.http_client(proxy=...)` uses it.
- `browser_sessions` passes it to Playwright's `launch(proxy=...)`.
- `oc` keeps the process environment.

Keep `trust_env=False` so a proxy is only used when the environment selects one.
Redact any credentials in proxy URLs from audit logs. Until this lands, a network
that requires a proxy is unsupported for the HTTPX paths, and the docs should say so
plainly.

### 13.3 State after this pass

- **Closed:** S1/R1, plus everything closed in §12, now committed in `3e2d157`. The
  response log status changes from "uncommitted" to the commit.
- **Open, accepted by both reviewers:**
  - R3 (Medium): explicit proxy support.
  - R2 (Low): typed command context, when the adapters are next touched.
- **Deferred with triggers:**
  - A11: a second provisioned resource in a scenario.
  - A9/T1: versioned product schemas plus credentials.
  - A12 deployment: provisioning the limited directory-read account.

There are no remaining disagreements between the two reviews. Next step: implement R3
as its own commit, so it gets the first real diff review on top of the baseline.

---

## 14. Sixth pass: two-axis code review of the full baseline (2026-11-09)

- **Diff:** `git diff d963a88...HEAD`. Commits `3e2d157` and `9bfc825` cover 262 files
  and about 34k lines.
- **Method:** two independent reviewers ran in parallel.
  - **Standards:** `AGENTS.md`, `docs/cli-maintenance.md`, `docs/audit.md` and
    `docs/automation.md`, plus a baseline of Fowler code smells. Anything ruff or
    mypy enforces was skipped.
  - **Spec:** the "User decisions and working conventions" section of `AGENTS.md`,
    `docs/command-identities.md` and the linked behavior guides.
- **Excluded:** known open items R2 and R3, and the documented direct-Keycloak user
  and group deviations.
- **Verification:** I checked every finding kept below against the code. Two findings
  from each reviewer were dropped because they quoted superseded requirements.

The axes are reported separately on purpose. A change can follow every convention
and still implement the wrong thing, or the reverse.

### 14.1 Standards

#### Documented-standard violations

**CS1. Destructive confirmation prompts because a terminal is attached — Medium**

- **Evidence:** `cli_support.confirm_removal` (`cli_support.py:124-135`) prompts
  whenever `sys.stdin.isatty()` is true and no `--confirm-*` flag was given. It never
  checks `args.interactive`. It is called from realm removal (`realm_cli.py:404`),
  subscription removal (`subscription_cli.py:168`) and model undeploy
  (`model_cli.py:203`). API-key removal correctly requires `--interactive` first
  (`api_key_cli.py:143-144`).
- **Standard:** `AGENTS.md:32`: "`--interactive`/`-i` opts into prompts; there is no
  … automatic interactive mode based on terminal presence." The same line also says
  "Preserve destructive-operation confirmation requirements."
- **Impact:** The same `ag remove … --apply` behaves differently in a terminal and in
  Jenkins, and it behaves differently from `remove api-key`. Copying a command line
  that works in CI into a terminal can block on an unexpected prompt.
- **Recommendation:** Prompt for the typed target name only with `-i`. Otherwise
  require `--confirm-<kind> NAME` and fail with the existing message. This keeps the
  confirmation requirement while removing the decision based on the terminal. Add a
  test that runs with a terminal attached but no `-i` and expects the "requires
  confirmation" error.

**CS2. Gateway prompt duplicated outside `configuration.py` — Low**

- **Evidence:** `tenant_auth.py:61-63` repeats the
  `input("Tenant gateway HTTPS URL: ")` prompt that `configuration.resolve_gateway`
  already owns (`configuration.py:265-270`).
- **Standard:** `AGENTS.md`, "Shared utility configuration": "Use `configuration.py`
  for … gateway resolution."
- **Recommendation:** Have `tenant_auth` call `configuration.resolve_gateway`, or the
  tenant adapter's equivalent, instead of prompting itself.

#### Baseline smells (judgement calls)

**CS3. Duplicated code: tenant replay builders — Low-Medium**

- **Evidence:** The same steps appear in `tenant_model_cli.py:58-77`,
  `tenant_subscription_cli.py:62-81`, `api_key_cli.py:148-167` and
  `session_cli.py:40-58`:
  1. a loop over `("environment_context", "tenant_ca_file", "user_token_env",
     "login_timeout", "session")`;
  2. `--interactive`;
  3. `browser_login_replay(args)`;
  4. `--insecure`/`--ephemeral`.
- **Recommendation:** Add `cli_support.tenant_replay_arguments(args)` next to the
  existing `replay_arguments`. The audit replay of tenant commands then can't drift
  between commands.

**CS4. Duplicated code: interactive prompt idioms — Low**

- **Evidence:**
  - The yes/no selection loop (`while True: ask(... "[y/N]") ... "Enter yes or no."`)
    appears in `group_picker.py:24-31`, `subscription_cli.py:72-80` and
    `model_cli.py:134-142`.
  - The "Apply …? [y/N]" prompt is inlined in `api_key_cli.py:140`,
    `resource_cli.py:214`, `organization_cli.py:273` and `directory_cli.py:144`.
  - The "`--interactive` needs a terminal" guard is copied into 8 adapters, for
    example `session_cli.py:35`, `api_key_cli.py:61`, `provider_cli.py:49` and
    `realm_cli.py:239`.
- **Recommendation:** Add `cli_support.ask_yes_no(question)` and
  `cli_support.confirm_apply(summary)`. Run the terminal guard once in `main`
  (or in common option handling) when `args.interactive` is set. `AGENTS.md`
  requires the same simple choice style everywhere, and one helper guarantees it.
  CS1 fits here as well.

**CS5. Shotgun surgery: the audit allowlist — Low-Medium**

- **Evidence:** `audit.py:40-160` keeps hand-written `values` and `flags` sets that
  cover every CLI option. A verb/kind table follows at `audit.py:173-184`. Every new
  parser option therefore means a second edit in `audit.py`. The original review
  found the two had already diverged once, on `--patch`/`-p`, which was intentional
  that time.
- **Recommendation:** Generate the allowlist from parser metadata. Mark sensitive
  options at the place they are registered, for example
  `add_argument(..., help=..., ).audit = "omit"` or a small registry in
  `configuration.py`. Then `audit.py` only reads the parser. A test that every parser
  option is either allowlisted or explicitly marked as omitted would also prevent
  silent gaps.

**CS6. Evidence lost when cleanup fails — Low**

- **Evidence:** `testing/resources.py:148-154` catches `except Exception` during key
  cleanup and raises `AgError(...) from None`. That drops the cause entirely: no
  exception type, step or status code is kept.
- **Standard tension:** `AGENTS.md`, "Reliability": "retries must retain the first
  failure and its evidence", and "Attach … sanitized diagnostics to failures".
  Redaction is the right intent, but it doesn't require throwing everything away.
- **Recommendation:** Record a sanitized cause in the receipt and the audit event:
  the exception type, plus the `status_code`/`product_code` for an `HttpStatusError`.
  Keep the error message itself redacted.

#### Dropped after verification

- **"No `--payload`/`--input-schema` on every leaf command."** That quotes a
  superseded requirement. The current `AGENTS.md:31` replaced the JSON payload design
  with `-f`/`--filename` resource documents and says "Do not add per-command JSON flag
  bags".

#### Checked and clean

- `--insecure` is opt-in.
- `connections.tls_context` is the only TLS constructor.
- Inference imports nothing from the browser, tenant or login modules.
- Page objects use role and test-id selectors.
- The two remaining sleeps (`browser_sessions.py:205`, `:703`) wait only on a local
  socket and have deadlines.

### 14.2 Spec

#### (b) Behaviour not asked for

**CP1. `--insecure` turns off TLS verification without a recorded exception — Medium (decision)**

- **Evidence:**
  - `connections.tls_context(insecure=True)` returns `verify=False`
    (`connections.py:17-18`).
  - Browser sessions set `ignore_https_errors` (`browser_sessions.py:385`).
  - The flag is available on `ag query`, `ag create api-key` and the tenant catalog
    reads.
  - It is documented as test-only (`docs/cli/configuration.md:181`), and each use is
    audited (`inference_tls` event).
- **Spec:** `AGENTS.md`, "Reliability": "Keep TLS verification enabled and use
  configured CA trust." The spec has no exception for it.
- **Recommendation:** This is a user decision.
  - **Option 1:** record a narrow exception in `AGENTS.md`, for example "`--insecure`
    is allowed only for disposable lab gateways, never in Jenkins". Then enforce it,
    for example by refusing `--insecure` when `CI`/`JENKINS_URL` is set.
  - **Option 2:** remove the flag and require `--tenant-ca-file`.

  Don't leave a documented test-only switch that the policy forbids.

#### (c) Implemented, but the implementation looks wrong

**CP2. An organization rename skips the protection and name checks — High (safety)**

- **Evidence:**
  - `resource_cli.py:193-196` calls `is_protected("organization", ...)` only on the
    **current** `metadata.name`.
  - `patching.py:23` allows `metadata.name` to be patched for `Tenants`.
  - The new value is checked neither against the protection policy nor against the
    DNS-name rule.
  - So `ag patch organization qe-acme -p '{"metadata":{"name":"saas"}}' --apply`
    passes every client-side guard. The same goes for renaming to a `grid-tenant-N`
    pattern or a name in the environment's `protected.organizations`.
- **Spec:**
  - `AGENTS.md`, "Resource operations and cleanup": "Protect `saas`, `main`,
    built-in/shared realms and the other configured protected resources."
  - `docs/resource-utilities.md`: `metadata.name` must be a "lowercase DNS name".
- **Impact:** Renaming a test organization to a protected name can shadow or collide
  with a shared tenant. It also makes later protected-name checks refuse to clean the
  renamed resource up. The server may reject some of these cases, but the utility's
  own guarantee is broken.
- **Recommendation:** In the `Tenants` patch path, validate the **resulting**
  `updated["metadata"]["name"]`:
  - It must be a lowercase DNS label, using the validator `organization_cli` already
    uses for creation.
  - It must not be protected (`is_protected("organization", new_name)`).

  Add regression tests for renaming to `saas`, to `grid-tenant-1`, to a configured
  protected name, and to an invalid DNS value.

**CP3. Realm removal does not consult CPA for dependent organizations — Low (accepted risk; already decided)**

- **Evidence:** `keycloak/removal.py:114-130` checks only shared-realm IdPs and
  organizations plus local receipts. A CPA tenant whose OIDC issuer points at the realm
  (`organization_cli.py:78`) but has no reconciled IdP yet would not block deletion.
- **Spec:** `AGENTS.md`: "Realm removal refuses active organization/IdP dependencies."
- **Status:** This was decided under A4. Sol kept realm-only removal free of CPA
  credentials and availability, and I accepted that. It is recorded here only so the
  residual window is explicit.
- **Optional, cheap mitigation:** when provider configuration is present, *also* run a
  best-effort CPA `Tenants` check that matches the realm's issuer. Warn on failure
  rather than refusing, so removal never comes to depend on CPA.

#### Dropped after verification

- **"No `--payload`/`--input-schema`."** Superseded, as in §14.1.
- **"No versioned JSON output contract; `ag query` has no `--output`."** The current
  `AGENTS.md:31` says "Do not add … wrapper result envelopes". `ag query` streams the
  provider's native chunks by design.

#### Checked and consistent with the spec

- `--as` rejects options from the other path (`catalog_cli.py:66-76`).
- Patch handling is a restricted RFC 7396 merge, with field masks, version lock and
  readback.
- The group picker shows a complete unnumbered list, asks yes/no per group, and uses
  the "AI Grid Tenant User groups" label.
- The `.test` email guard is in place (`keycloak/users.py:75`).
- Subscription removal opens CPA only.
- Creation uses the read-only directory connection.
- `ag query` is browser-free.
- `ag get usage` has no `--view`.
- Realm dependency checks run before `--allow-unmanaged` is honored.
- Model undeploy surfaces dependent subscriptions.

### 14.3 Summary

- **Standards:** 6 findings. CS1–CS2 break documented standards; CS3–CS6 are
  judgement calls. The worst is CS1, the destructive prompt triggered by a terminal.
- **Spec:** 3 findings. CP1 needs a decision, CP2 must be fixed, and CP3 is an
  accepted risk. The worst is CP2, an organization rename that bypasses protection.

**Suggested order:**

1. **CP2:** small and safety-relevant.
2. **CS1:** a one-line condition change plus a test.
3. **CP1:** the user's decision.
4. **CS3–CS5:** together, as one `cli_support` and audit cleanup.
5. **CS2, CS6:** when those files are next touched.

Make each one its own commit on top of `9bfc825`.

---

## 15. Seventh pass: architecture deepening opportunities (2026-11-09)

This pass looks for places to **deepen** modules: to put more behaviour behind a
smaller interface, so that callers get more leverage and maintainers get locality.

**Vocabulary** (used exactly as defined):

- **Module:** anything with an interface and an implementation.
- **Interface:** everything a caller must know to use the module, including its
  invariants, ordering constraints and error modes.
- **Depth:** behaviour per unit of interface.
- **Seam:** where an interface lives, so behaviour can change without editing there.
- **Adapter:** a concrete thing that fills a seam.
- **Leverage:** what callers gain from depth.
- **Locality:** change and bugs concentrated in one place.

The **deletion test** asks: if this module were deleted, would its complexity
concentrate somewhere (it was earning its keep) or just move to its callers (it was
a pass-through)?

**Method:**

- The git history is a single baseline commit, so the hot spots come from §§1–14.
  - There is no `GLOSSARY.md`.
  - The two files in `docs/adr/` are research notes, not decisions, so nothing here
    re-opens a recorded decision. Where a candidate touches an agreed review decision
    (A5, A11, or the API-boundary deviations), this section says so.
- One exploration agent walked `src/ai_grid_e2e` and `tests/unit`. I checked its main
  counts against the tree:
  - the deferred-JSON check is copied 6 times;
  - there are 62 writes to `args.*` across 14 modules;
  - there are separate replay builders: `cli_support.replay_arguments`,
    `tenant_replay_arguments`, `tenant_auth.browser_login_replay`,
    `model_cli.model_replay`, plus inline lists;
  - `tenant_auth.py` and `tenant_connection.py` open with the same docstring.
- **Caveat:** the tree had about 158 uncommitted changed paths during this pass
  (Sol's in-progress work, for example `cli_audit.py` and `command_context.py`), so
  line numbers may shift.
- The visual version (before/after diagrams) was generated as a local HTML report.
  It is not part of the repository.

**Already improved:** the audit option allowlist (CS5) is now built from parser
metadata (`cli_audit.py:11-53`, `AuditParser` with an `audit_policy` on each option).
Only the verb/kind regex table at `audit.py:105-116` is still hand-written.

**Rough sizes:**

- 62 writes to `args.*` across 14 modules;
- about 9 places hold a per-kind table;
- 52 references to `allow_unmanaged` across 13 files;
- tests patch `builtins.input` 23 times and `sys.stdin.isatty` 19 times;
- 33 tests assert on `replay_argv`/`replay_command`.

### AR1. One mutation runner: plan → preview → consent → replay → apply → show — **Strong**

**Dependency:** in-process, with a terminal reader injected.

- **Files:**
  - `realm_cli.py:359-448`
  - `subscription_cli.py:144-227`
  - `model_cli.py:153-230`
  - `organization_cli.py:139-219`
  - `api_key_cli.py:130-181`
  - `resource_cli.py:121-162`
  - `directory_cli.py:128-164`
  - `cli_support.py:48-248` (`show`, `confirm_removal`, `replay_arguments`)
- **Problem:** each mutating command hand-sequences the same six steps, and the copies
  have drifted:
  - The deferred-JSON-output check is copied 6 times.
  - **There are four deletion-confirmation implementations:**
    - `cli_support.confirm_removal`, which audits `deletion_confirmation`;
    - `organization_cli.py:152-160`, which sends **no audit event**;
    - `api_key_cli.py:139-145`;
    - the cluster patch at `resource_cli.py:139-146`.
  - **There are two replay policies.** `cli.dispatch` (`cli.py:172-186`) replays the
    raw argv for 8 hard-coded kinds; the other commands build a resolved argv.
  - **The plan has three different shapes:**
    - `plan.summary()` is a method (Keycloak and subscription plans);
    - `OrganizationPlan.summary` is a field;
    - `plan_model` returns a plain dict.
  - `cli_support.show` (`cli_support.py:48-116`) chooses what to print by probing
    which keys the summary dict has.
  - CS1 (a terminal triggers the prompt) exists in only one of the four confirmation
    copies.
- **Deepening:** a runner module owns the sequence and its invariants: when to defer
  output, where the preview goes, the consent rules, the replay audit event, apply,
  and show. A resource kind supplies only four things at the seam: plan, apply,
  confirmation target and replay fields.
  - Seven adapters (realm, subscription, model, organization, api-key, patch, user)
    would fill that seam, so it is a real seam, not a hypothetical one.
- **Deletion test:** delete `cli_support.py` today and its complexity spreads back into
  the seven command modules. It is a grab-bag, not a deep module. The runner would
  concentrate that complexity.
- **Tests:** consent and replay rules get tested once against the runner with a fake
  plan. Most of the 23 `input` and 19 `isatty` monkeypatches go away. Full-transport
  CLI tests (`test_subscriptions.py:252-440`, `test_models`, `test_cpa_organizations`,
  `test_api_keys`) can shrink to per-kind plan and apply checks.
- **Fixes in one place:** CS1, CS3 and CS4 from §14, and the unaudited organization
  confirmation.

### AR2. An invocation value instead of a mutated `argparse.Namespace` — **Strong**

**Dependency:** in-process.

- **Files:**
  - `provider_cli.py:39-44`, `:91-102`: `resolve_provider_target` overwrites
    `args.provider_*`, sets `args.context = None` and rewrites `args.kubeconfig`.
  - `directory_cli.py:285-286`: `setattr` for every `DirectoryOverrides` field.
  - `directory_cli.py:308`: `args.url = kc.base`.
  - `subscription_cli.py:117-142`: saves `context`, `cluster` and `kubeconfig`,
    clears them for provider resolution, then restores them for directory resolution.
  - `tenant_auth.py:97-99`.
  - `command_context.py` (29 lines).
  - `cli_support.py:168-183`: replay builders read the mutated `args`.
- **Problem:**
  - Resolved state has two carriers: 62 `args` writes, plus a `CommandContext` that
    holds only part of the state.
  - A replay is correct only if resolution ran first, and in the right order. This is
    an ordering constraint that nothing enforces.
- **Deepening:** resolve once into an *invocation* value. It holds the provider,
  directory and tenant targets and the original kubeconfig, and it can produce its
  own replay flags. Adapters read from it; `args` is read-only after parsing.
- **Deletion test:** `command_context.py` is shallow and would be absorbed.
- **Tests:** removes resolver monkeypatches such as
  `resource_cli.resolve_provider_target → None` and
  `cli.resolve_target`/`keycloak_connection → forbidden`
  (`test_subscriptions.py:408-409`, `test_resource_extensions`).
- **Relationship:** this closes R2 completely, and AR1 needs it first. The runner
  needs one carrier to read resolved state from.

### AR3. One browser sign-in module behind the tenant session — **Strong**

**Dependency:** local-substitutable (Playwright and the Unix-socket worker).

- **Files:**
  - `tenant_connection.py:54-185`
  - `browser_sessions.py:382-510`
  - `browser_login.py:105-119`
  - `tenant_auth.py`
  - `tenant_access.py:38` and `:157`
  - `tests/conftest.py:106`
- **Problem:**
  - **Duplicated sign-in flow.** The ephemeral branch of `_user_connection` and
    `BrowserOwner.launch`/`acquire` each implement the same steps:
    1. import Playwright;
    2. build launch options (channel, proxy, headless);
    3. `navigate_login`;
    4. `automatic_login` or `wait_for_login`;
    5. `browser_error` classification.
  - **Import cycle.** `tenant_connection`, `browser_sessions` and `browser_login`
    import each other through 5 function-level imports.
  - **Two-faced `tenant_auth`.** It has the same docstring as `tenant_connection`,
    re-exports five of its names, and adds CLI `settings()` that writes into `args`.
    Tests import connection behaviour through it.
  - **Typed value goes untyped.** The `TenantTarget` TypedDict becomes
    `dict[str, Any]` at `user_connection`.
- **Deepening:** a single browser sign-in module (launch, navigate, automatic or manual
  wait, error classification) that both the ephemeral path and the daemon owner call.
  `tenant_auth` becomes a pure CLI adapter, and `TenantTarget` stays typed end to end.
  - Two adapters (real Chrome, and a fake page in tests) make the seam real.
- **Deletion test:** delete `tenant_auth` and nothing concentrates; it is mostly a
  pass-through.
- **Tests:** about 30 monkeypatches across `browser_sessions` (8), `tenant_connection`
  (8, including `importlib`), `session_cli` (6) and `tenant_auth` (9) collapse onto
  one fake browser at the sign-in seam.
- **Decision note:** keep the live-browser daemon. The user chose it, and A5 accepted
  it. The deepening is only at the sign-in seam.

### AR4. One per-kind resource descriptor — **Worth exploring**

**Dependency:** in-process.

- **Files:** the same kind knowledge is held in about 9 places:
  - `resource_files.FIELDS`/`VERBS` (`resource_files.py:19-74`), plus `kind ==` rules
    at `:134-148` and `:257-271`;
  - `patching.FIELDS` (`patching.py:8-24`);
  - `resource_cli.SERVICES` (`resource_cli.py:29-34`);
  - 5 `service ==` checks in `provider_resources.py`;
  - 6 `service ==` checks in `catalog_cli.py:85-145`;
  - parser wiring per kind (`cli.py:61-163`);
  - the `realm_cli` kind cascade and help dict (`realm_cli.py:53-200`);
  - `command_handlers.HANDLERS` plus a special case in `invoke` (`:31-37`);
  - the `cli.dispatch` kind list (`cli.py:172-181`);
  - the `audit.safe_argv` verb/kind table (`audit.py:105-116`).
- **Problem:**
  - Adding a kind touches up to 9 files.
  - The model patch policy is split: the replicas/scaling rule is at `patching.py:57`,
    the placement rule at `provider_resources.py:159`.
  - **CP2 is a symptom.** The organization rename bypasses protection and the name rule
    because those rules are not attached to the patchable `metadata.name` field.
- **Deepening:** one descriptor per kind that the parser, `-f` expansion, patching and
  audit all read. It holds:
  - the document fields and the provider service;
  - the patchable fields, each with its validation and protection rule;
  - the name rule and the handler.

  `patching` takes on the per-service rules.
- **Deletion test:** `patching.py` earns its keep (merge, version guard, verify). The
  scattered tables do not; they only move.
- **Tests:** `test_resource_files`, `test_audit` and the patch-guard tests become
  table-driven.

### AR5. One ownership module: local receipts plus backend markers — **Worth exploring**

**Dependency:** local-substitutable (filesystem) plus ports & adapters (remote
annotations and attributes).

- **Files:**
  - **Local inventories:**
    - `api_keys.KeyInventory` (`api_keys.py:20-50`) and
      `organizations.OrganizationInventory` (`organizations.py:79-98`) are
      near-identical: a sha256-scoped JSON file, record validation, and
      `write_private`.
    - `testing/resources.OwnedTestKey` keeps a third receipt, `run.json`
      (`testing/resources.py:57-69`).
  - **Server-side markers:**
    - `subscriptions.SUBSCRIPTION_OWNER` (`:15`, `:288`) and `models.MODEL_OWNER`
      (`:13`, `:237`);
    - `keycloak/ownership.OWNER`/`INVENTORY` and `keycloak/users.USER_OWNER`
      (`:29`, `:599`);
    - `keycloak/receipts.RECEIPT`.
- **Problem:**
  - "Is this mine, and may I delete it?" has six implementations, each with its own
    `--allow-unmanaged` gate (52 references across 13 files).
  - `keycloak/receipts.py` (42 lines) is used once, through a lazy import
    (`removal.py:121`).
- **Deepening:** one ownership module with two shapes behind one interface:
  - a local receipt store: scope, record, verify;
  - a marker policy: mint, read, verify, unmanaged override, with an adapter per
    backend (CPA annotation, Keycloak attribute).
- **Deletion test:** `receipts.py` and `ownership.py` are shallow; their content only
  moves into `removal.py` and `realm.py`.
- **Tests:** ownership-refusal tests, now spread across `test_api_keys`, `test_models`,
  `test_users`, `test_groups` and `test_subscriptions`, would run against the store and
  policy directly.
- **Decision note:** this touches **A11**. Existing markers and receipts need a
  versioned migration, so only re-open it together with A11, when a second provisioned
  resource enters a scenario. It is the natural home for an opt-in `AG_RUN_ID`.

### AR6. Move user patch logic out of the CLI module — **Speculative**

**Dependency:** ports & adapters (remote Keycloak HTTP).

- **Files:**
  - `directory_cli.py:36-120` (`patch_user`) and `:166-210` (directory read cascade);
  - `keycloak/users.py`;
  - `provider_resources.py:131-198` (`PatchPlan`).
- **Problem:** domain logic sits inside a `_cli` module: validation, an optimistic
  re-read, group and role diffs, and readback. Pytest can't reach it without the CLI
  modules. It also uses a different plan/apply style (`apply=bool` re-plan) from the
  provider `PatchPlan`.
- **Deepening:** move it into `keycloak/users.py` as a plan/apply pair in the
  `PatchPlan` shape, so the AR1 runner can drive it.
- **Decision note:** user and group commands are documented API-boundary deviations
  slated for migration to product APIs (`docs/command-identities.md`). Deepening code
  that may be deleted has little payoff. Revisit only if those commands are kept.

### 15.1 Top recommendation

Do **AR2 (invocation value) first, then AR1 (mutation runner).**

- The runner needs one carrier of resolved state to read from. Today that state is
  spread across 62 `args` writes and a half-adopted `CommandContext`.
- AR2 closes R2.
- AR1 then concentrates consent, replay and output in one deep module, which fixes
  CS1, CS3, CS4 and the unaudited organization confirmation once.
- AR3 is independent and can proceed in parallel.
- AR4 is the structural fix behind CP2. Fix CP2 directly first, because it is a safety
  issue, then consider AR4.

This section proposes *where* to deepen, not interfaces. Each candidate should get its
own design discussion before any interface is chosen.

---

## 16. Multi-user view: user decisions (2026-11-09)

The user clarified how the framework should support multiple users:

- **A run covers many personas, and each test runs as a single persona.** Do not
  assume one test drives several users.
- **The persona comes from the configuration file.** That is intentional, and it
  stays: the scenario config selects the identity for the run.
- **A per-user default secret-file path is not a concern.**
- **Keep the review at the architecture level of §15.**

An earlier draft of this section proposed per-test persona selection, persona-keyed
session caches and a per-user secret path (MU1–MU5). Those proposals are **withdrawn
or rejected by the user** and should not be re-suggested. The §15 recommendations
(AR1–AR6) and their original ranking stand unchanged:

1. **AR2** (invocation value), then **AR1** (mutation runner).
2. **AR3** (browser sign-in module), in parallel.
3. **AR4** and **AR5:** worth exploring. AR5 only together with A11.
4. **AR6:** speculative.

Fix **CP2** (organization rename protection) directly first, because it is a safety
issue.

---

## 17. Eighth pass: Sol's implementation and architecture responses (2026-11-09)

This pass checks the three new sections of [Sol's response](review-by-sol.md):

- "Independent self-review with Opus fifth pass" (SR1–SR4);
- "Implementation response to self-review and Opus section 14";
- "Architecture response to Opus sections 15–16".

All of it is **uncommitted** on top of `9bfc825`: 163 files changed, +2,665/−1,864
lines.

### 17.1 Verification

| Check | Result |
| --- | --- |
| `pytest tests/unit` | **848 passed** |
| ruff lint and format | Pass, 254 files |
| strict mypy | Pass, 73 source files |
| `cli_reference --check` | 0 changes |
| AR1 mutation runner | `mutations.run_mutation` (110 lines) is used by all 7 mutating adapters: realm, subscription, model, organization, api-key, provider patch and directory. The deferred-JSON check now exists **once** (`mutations.py:82`), down from 6. `confirm_target` audits every consent outcome, including `missing` and wrong values, so organization deletion is now audited. Replay is emitted after consent, with confirmations omitted. |
| AR2 invocation | `command_context.Invocation` is a frozen snapshot of the parsed options plus a typed `CommandContext` (environment, provider/directory/tenant targets, original kubeconfig). **There are 0 writes to `args.*` or `setattr(args, …)`** in the package, down from 62. |
| AR3 sign-in | `browser_login` (279 lines) owns runtime loading, launch, navigation, automatic or manual sign-in and error classification. `browser_login` and `browser_sessions` no longer import `tenant_connection`. `TenantTarget` moved to the neutral `tenant_target.py`. |
| CS1 | `confirm_target` prompts only when `interactive and sys.stdin.isatty()` (`mutations.py:37`). Otherwise it refuses and names the flag. |
| CP2 | The provider patch path validates the **new** organization name and checks both the old and new names against the protection policy (`provider_resources.py:149-157`, using the shared `organizations.validate_organization_name`). |
| R3 | `network.NetworkPolicy` feeds `connections.http_client(network=…)` and the Playwright launch options. Ambient proxies stay ignored. A change in network policy refuses browser-session reuse. |
| CP1 | `AGENTS.md:132` now records a "user-approved exception" for explicit `--insecure` on tenant and inference connections, including unattended runs. See the note in §17.3. |

### 17.2 Verdicts

| ID | Sol | Verdict |
| --- | --- | --- |
| AR1 | Implemented | **Agree, verified.** Consent, replay and output now have locality. Keeping resource-specific preview and consent *sequencing* inside the runner's callbacks, rather than one generic summary, is reasonable. Two small residues are in V1 and V2 below. |
| AR2 | Implemented | **Agree with the outcome.** No resolver rewrites options, and replay no longer depends on resolution order. The *shape* has one residue (V2). |
| AR3 | Implemented | **Agree, verified.** The remaining lazy import from the tenant transport to the worker is a one-way optional dependency, which is acceptable. The compatibility re-exports in `tenant_auth` are fine. |
| AR4 | Deferred until the next product kind | **Agree.** Designing the descriptor around a real new kind is the right trigger, and CP2 was fixed directly. |
| AR5 | Deferred with A11 | **Agree.** This matches §15's own condition. |
| AR6 | Deferred while the boundary deviation stands | **Agree.** This matches §15. |
| CS1–CS6 | Fixed | **Agree.** CS1 and CP2 are verified above. CS5 is now generated from parser actions. CS6 records the first sanitized cause in the receipt. |
| CP1 | Resolved by user instruction; `AGENTS.md` updated | **Agree on the outcome, subject to the user's confirmation** (§17.3). |
| CP3 | Accepted limitation; best-effort check declined | **Agree.** A warning-only CPA check could imply that coverage existed when it did not. The guide now documents the reconciliation window. |
| SR1 | Fixed (Sol's own finding) | **Agree, and this was a good catch.** It reopened B5, which I had closed in §12. My B5 verification checked selector-scoped guards, but not loss of eligibility through the enabled or role labels. |
| SR2 | Fixed | **Agree.** Keeping the one-time key secret and its minimal receipt before surfacing an audit failure is the right order. Regressions confirm exactly one POST. |
| SR3 | Fixed | **Agree.** Ownership readers now go through `read_private` with shape checks. This completes Q7. |
| SR4 | Fixed | **Agree.** `plan_organization`, `apply_organization`, `plan_patch` and `patch_resource` make the remaining provider operations reachable from pytest without the CLI. |
| R2 | Fixed by AR2 | **Agree.** Closed. |
| R3 | Fixed in code; real proxy validation pending | **Agree.** Move it to fixed, with live proxy validation tracked as an integration prerequisite. |
| MU1–MU5 | Excluded | **Agree.** This matches the user's decision in §16. |

### 17.3 Remaining observations

**V1. Dead `cli_support.confirm_removal` — Low.**
`cli_support.py:119` still defines the old confirmation helper, the one with the CS1
terminal behaviour, but nothing calls it any more. Delete it so nobody reintroduces
the terminal-based prompt by mistake.

**V2. `Invocation` resolves attributes through an implicit fallthrough — Low (shape).**
`Invocation` subclasses `argparse.Namespace` and answers attribute reads through
`__getattr__` (`command_context.py:41-63`), in this order:

1. `provider_*` names come from the provider target.
2. **Any `DirectoryTarget` field name** comes from the directory target:
   `context`, `cluster`, `url`, `namespace`, `route`, `kubeconfig`, `ca_file`,
   `token_env` and others.
3. Some tenant keys come from the tenant target.
4. Otherwise the original option is returned.

Consequences:

- **No type checking.** The typed targets are reached through an untyped attribute
  path, so mypy cannot check `args.namespace` or `args.context`.
- **Ambiguous names.** The same name means "what the user typed" before directory
  resolution and "what was discovered" after it. Replay relies on that deliberately
  (`cli_support.py:151-157`). Other readers, such as the `"context": args.context`
  summaries at `subscription_cli.py:133` and `realm_cli.py:392`/`:447`, get whichever
  value applies at that moment.
- **Partial inheritance.** The class inherits `Namespace` mainly so that existing
  adapter signatures keep working, while refusing writes. That is a mild *Refused
  Bequest*.

Sol's tests cover both resolution orders, so this is not a known bug.
**Recommendation:** in new or touched code, read resolved values explicitly
(`invocation(args).state.directory_target.context`) and reserve fallthrough for the
compatibility surface. Long term, adapters could take the `Invocation` itself instead
of `argparse.Namespace`, and the fallthrough could then be removed. Opportunistic,
not urgent.

**V3. `run_mutation` interface width — Low (watch).**
The runner takes 11 parameters, 7 of them optional: `confirmation`, `changed`,
`question`, `reader`, `target`, `before_apply`, plus the required callables. That is
acceptable for 7 callers. If an eighth caller needs another switch, group the optional
policy into one small `MutationPolicy` value rather than adding parameters, so the
runner stays deep.

**V4. Confirm the `AGENTS.md` TLS exception — user action.**
CP1 was resolved by Sol editing the security rule in `AGENTS.md:132`, citing an
earlier user instruction ("actually can we do like non verified https?") and later
requests for unattended execution. `AGENTS.md` is the user's decision record, and
this edit *relaxes* a security rule to include unattended runs. **The user should
confirm the wording reflects their decision**, in particular "including unattended
runs", before it is committed. If they confirm it, CP1 is closed.

**V5. Commit the work — process.**
This is again a large uncommitted diff (163 files). Commit it now, ideally in a few
logical commits:

1. SR fixes plus CP2 and CS1 (safety);
2. R3, network policy;
3. AR1–AR3, architecture;
4. review documents.

Later passes can then diff each change, and SR1-style regressions stay bisectable.

### 17.4 Net position

- **Closed (uncommitted):** AR1, AR2, AR3, R2, R3 (code), CS1–CS6, CP2, SR1–SR4.
- **Agreed deferrals:** AR4 (next product kind), AR5 (with A11), AR6 (boundary
  deviation), A11, A9/T1, and A12 deployment.
- **Accepted limitation:** CP3.
- **Open:**
  - V4 (user confirmation of the TLS exception) and V5 (commit);
  - V1–V3: Low, opportunistic.

The framework now has a single mutation runner, an immutable invocation, one sign-in
module and library-level operations for organization lifecycle and provider patching.
That meets the architecture-level recommendations of §15 for the agreed scope. There
are no remaining disagreements between the two reviews.

---

## 18. Keycloak boundary clarified: impact on the review (2026-11-09)

### 18.1 The decision

The user clarified the identity model (uncommitted `AGENTS.md`, "Scope and
collaboration" and "Company realms, groups and users";
`docs/command-identities.md#customer-idp-and-keycloak-reference-implementation`):

- **Production customers bring their own IdP.** Grid organization onboarding connects
  it through CPA's supported identity configuration and doesn't require a Keycloak
  realm.
- **Keycloak is the maintained reference implementation of the customer IdP.** Its
  provisioning utilities are **permanent supported exceptions** to the product-API
  rule, not temporary workarounds:
  - realm create, remove, get and list;
  - user and group create, remove and inventory;
  - user patches for enabled state, group membership and broker roles.

  No product API is expected to replace them.
- **Subscription group discovery from Keycloak is opt-in** with
  `--groups-from-keycloak`. The subscription library uses CPA only, and the default
  CLI path takes the supplied groups or manual interactive entry. Discovery is never
  inferred from configured Keycloak settings.
- **Keycloak-specific items stay scoped to the reference implementation:**
  provisioning, group discovery and password-form automation. Unsupported
  external-IdP flows are reported, not assumed.

### 18.2 Effect on earlier findings

| Item | Before | Now |
| --- | --- | --- |
| User/group commands as "API-boundary deviations" (§1–§8 framing; excluded from the §14 spec review; the reason given for deferring AR6) | Temporary, awaiting migration to product APIs | **Withdrawn framing.** They are first-class, permanent reference-IdP utilities and are reviewed like any other part of the framework. |
| **AR6:** move user patch logic out of the CLI module | Speculative; deferred "while the boundary deviation stands" | **Strong; do it next.** See §18.3. |
| **A12:** read-only discovery runs with an admin credential | Fixed in code (read token required); deployment pending | **Lower risk: Low.** The default subscription path never touches Keycloak. Only `--groups-from-keycloak` does, and it already requires the read token. Provisioning the limited account is needed only by teams that use the opt-in. |
| **AR5:** one ownership module | Deferred with A11 | **Unchanged deferral, but the seam is now certain.** The Keycloak markers are permanent, so CPA annotations and Keycloak attributes are two real adapters. When A11 arrives, the marker-policy seam is justified. |
| **AR4:** per-kind descriptor | Deferred to the next product kind | Unchanged. Realm, user and group are permanent kinds the descriptor must cover. |
| **CP3:** realm removal doesn't consult CPA | Accepted limitation | Unchanged and consistent. Realm removal applies only to reference-IdP realms. |

### 18.3 AR6 revised: a user-patch plan/apply in `keycloak/users.py` — **Strong**

**Dependency:** ports & adapters (remote Keycloak HTTP), already fronted by `Keycloak`.

- **Evidence:**
  - `directory_cli.patch_user` (`directory_cli.py:38-120`) holds all the user-patch
    domain logic inside a CLI module: validation, the protection check, the
    optimistic re-read, group and role diffs, and readback.
  - `keycloak/users.py` already has the matching shapes for the other lifecycle
    operations (`plan_user`/`apply_user` at `:342`/`:509`, and
    `plan_user_removal`/`remove_user` at `:609`/`:642`).
  - The tests reach the logic through the CLI module and monkeypatch its internals:
    - `from ai_grid_e2e.directory_cli import patch_user` (`test_resource_extensions.py:17`);
    - `monkeypatch.setattr(directory_cli, "find_user", …)` (`:320`).
  - The directory read cascade (`directory_cli.py:166-210`) has the same placement
    problem.
- **Why now:** the original reason to defer (the code might be deleted) no longer
  holds. Reference-IdP users are what persona scenarios provision, so the patch
  operation must be reachable from pytest without the CLI. That is the same goal SR4
  met for organization lifecycle and provider patching.
- **Deepening:**
  - Add `plan_user_patch(kc, options, patch) -> UserPatchPlan` and
    `apply_user_patch(kc, plan)` beside `plan_user`/`apply_user`, with the same
    plan-object shape.
  - `directory_cli` keeps only parsing, prompting and the `run_mutation` call
    (AR1).
  - Directory reads move to library `list_*`/`get_*` functions in `keycloak/`.
- **Deletion test:** `directory_cli` shrinks to an adapter, and the user-lifecycle
  knowledge concentrates in `keycloak/users.py`.
- **Tests:** patch tests import from `keycloak.users` and use the existing Keycloak
  fakes, and the `directory_cli.find_user` monkeypatch goes away.

### 18.4 IdP seam observations

**I1. Keycloak is well contained; one generic module leaks — Low.**

- Only these modules import the `keycloak` package:
  - the package itself;
  - `directory_access`, `directory_cli`, `realm_cli` and `group_picker`;
  - `subscription_cli`, for the opt-in discovery only;
  - **`cli_support`**, which imports `GroupOptions`, `RealmOptions` and `UserOptions`
    (`cli_support.py:12-14`) and lists `keycloak.*` field-to-flag mappings
    (`:23-24`).
- `cli_support` is the shared CLI helper for every command, so a generic module
  depends on the reference-IdP kinds.
- Provider, tenant, inference, subscription-library and organization modules are free
  of Keycloak.
- **Recommendation:**
  - Move the Keycloak option-type usage out of `cli_support` into `realm_cli` or
    `directory_cli`, or have those modules register their own field-to-flag mappings.
  - Add a rule to `test_framework_boundaries.py` that only the directory adapters and
    `subscription_cli` (opt-in) may import `ai_grid_e2e.keycloak`. That keeps the
    reference IdP from leaking into product-API code.

**I2. Login automation: keep it a single Keycloak adapter; add no IdP seam yet — no
action.**

- `browser_login.KeycloakLoginPage` is the only automatic form adapter. External
  IdPs use the generic manual path, `wait_for_login`.
- With one adapter, an "IdP login" seam would be hypothetical, so don't introduce
  it now.
- Introduce it when a second customer IdP needs unattended login. Until then, the
  user's rule applies: report unsupported external-IdP automation explicitly. The
  existing refusal to type credentials outside the configured login origin already
  enforces that.

**I3. Organization onboarding already supports bring-your-own IdP — no action.**
`organization_cli` accepts `--issuer` or `--idp-config-file` as alternatives to
`--realm`/`--keycloak-url`, and the help text says "no Keycloak calls". That matches
the user's decision.

### 18.5 Updated order

1. **V5:** commit the working tree.
2. **AR6** (§18.3): user-patch plan/apply and directory reads into `keycloak/`.
3. **I1:** remove the `cli_support` → `keycloak` dependency and add the layering rule.
4. V1–V3 opportunistically.
5. AR4 and AR5 on their agreed triggers.

### 18.6 AR6 status check (2026-11-09, after Sol's update)

Sol's response accepts AR6 as follow-up work and withdraws the old boundary-based
deferral ("User decision: Keycloak directory exceptions" and "Clarification:
permanent reference-IdP support" in `review-by-sol.md`). It also states that **the
extraction is not implemented**. The code confirms this:

- `patch_user` is still at `directory_cli.py:38`.
- `keycloak/users.py` has no user-patch plan/apply functions.
- `tests/unit/test_resource_extensions.py:17` still imports `patch_user` from
  `directory_cli`, and `:320` still monkeypatches `directory_cli.find_user`.

**Verdict:** the decision is settled (AR6 is accepted, and both reviews agree); the
implementation is pending. The §18.3 recommendation and the §18.5 order stand.

---

## 19. Ninth pass: Sol's recheck of sections 17–18 (2026-11-09)

**State:**

- The user committed the previous working tree as `d227f86` ("architecture review":
  178 files, +5,244/−2,181).
- Sol's new pass ("Recheck of Opus sections 17–18" in `review-by-sol.md`) is
  **uncommitted on top of `d227f86`**: 23 files, including the new
  `keycloak/inventory.py` and `tests/unit/test_directory_library.py`.

### 19.1 Verification

| Check | Result |
| --- | --- |
| `pytest tests/unit` | **892 passed** |
| ruff lint and format | Pass, 258 files |
| strict mypy | Pass, 75 source files |
| `cli_reference --check` | 0 changes |
| **AR6** | `keycloak/users.py` now has `UserPatchPlan` (`:655`), `plan_user_patch` (`:672`) and `apply_user_patch` (`:732`). `keycloak/inventory.py` has `list_/get_` functions for realms, users and groups. **`patch_user` is gone from `directory_cli.py`**, which shrank from 220+ lines of mixed logic to an adapter (`directory_command`, overrides, credentials and target resolution). Tests now go through the library and the Keycloak HTTP fake (`test_directory_library.py`), without patching `directory_cli.find_user`. |
| **AR6 safety** | `apply_user_patch` refuses a plan from a different deployment, then **re-plans and compares the previewed state** before writing (`users.py:739-744`). That closes a race the old CLI-only code had: a change made during review was silently accepted. Partial-write limits are documented, with no false transaction claim. |
| **I1** | `cli_support.py` no longer imports any Keycloak type. Its only mention is a `"keycloak_url"` summary key in `show()`. Outside `keycloak/`, only `directory_access`, `directory_cli`, `realm_cli`, `group_picker` and `subscription_cli` import the package. `test_framework_boundaries.py:41-53` enforces this. |
| **V1** | `confirm_removal` has been removed from the source and tests. `mutations.confirm_target` is the only destructive-consent implementation. |
| **V2** | Connection replay reads the typed targets explicitly. The `Invocation.__getattr__` fallthrough is retained for the other adapters as a compatibility surface. |

### 19.2 Verdicts

| ID | Sol | Verdict |
| --- | --- | --- |
| AR6 | Implemented | **Agree, verified. Closed.** The stale-preview check is an improvement beyond what §18.3 asked for. |
| I1 | Implemented | **Agree, verified. Closed.** |
| V1 | Implemented | **Agree, verified. Closed.** |
| V2 | Adopted for replay and touched code; fallthrough retained | **Agree.** That is the opportunistic scope I recommended. It stays Low and open as a migration item, not a defect. |
| V3 | Watch; no redesign | **Agree.** No new runner parameter was added. |
| V4 / CP1 | Declines to ask the user for confirmation again; cites earlier session authorization | **Agree that Sol should not keep asking.** This item is addressed to the user, not to Sol. The `AGENTS.md:132` wording stands as written unless the user changes it, and the user can close V4 by saying so. It stays as a user action. |
| V5 | Process item deferred by Sol | **Closed by the user:** `d227f86` committed the 178-file tree. The new 23-file pass is a small, coherent change (AR6 + I1 + V1 + V2) and can be committed as one commit. |
| I2, I3 | No action | **Agree.** |
| AR4, AR5, A11 | Agreed deferrals retained | **Agree.** As §18.2 noted, the permanent Keycloak adapter makes the ownership seam concrete when A11 arrives. |
| A12 | Optional deployment prerequisite for `--groups-from-keycloak` only | **Agree.** Low. |

### 19.3 One new observation

**V6. `UserPatchPlan.state` is an untyped string-keyed dict — Low (judgement).**

- **Evidence:** `apply_user_patch` unpacks seven entries by string key:
  `path`, `current`, `memberships`, `definitions`, `role_path`, `existing_roles`
  and `definitions_roles` (`users.py:746-752`).
- **Why it matters:** the plan *is* the interface between preview and apply. With a
  dict, mypy can't catch a missing or renamed key, and a typo would surface only at
  apply time. That is a mild case of *Primitive Obsession*.
- **Recommendation:** when the module is next touched, make the state a small frozen
  dataclass (`UserPatchState`). Equality comparison for the stale-preview check keeps
  working unchanged.

### 19.4 Net position

- **Closed:** AR1, AR2, AR3, AR6, I1, V1, V5 (by `d227f86`), and everything closed
  in §17.
- **Open, Low, opportunistic:** V2 (fallthrough migration), V3 (watch) and V6 (typed
  plan state).
- **User action:** V4. Confirm or adjust the `AGENTS.md:132` TLS exception wording,
  or simply leave it, which keeps it as written.
- **Agreed deferrals:** AR4 (next product kind), AR5/A11 (second scenario resource
  plus migration contract), A9/T1 (versioned schemas), and A12 deployment
  (`--groups-from-keycloak` users only).
- **Accepted limitation:** CP3.
- **External validation still pending:** live acceptance, a real proxy, directory
  reader permissions and authoritative schemas.

All architecture recommendations from §15 are now either implemented (AR1, AR2, AR3,
AR6) or deferred on agreed triggers (AR4, AR5). There are no disagreements between the
two reviews. **Next step:** commit the 23-file pass.

---

## 20. AR4 and AR5 implemented by Opus: notes for verification (2026-11-09)

**Context:** The user asked me to implement AR4 and AR5 within a bounded scope,
because there are **no existing resources**. This is the initial design, so
architecture and maintainability come first and no marker or receipt migration is
needed. This is the first change in this review written by the reviewer rather than
by Sol, so **it needs independent verification**.

**State:**

- Uncommitted on top of `2e31649`: 25 modified files (+234/−453), plus 3 new modules
  and 2 new test files.
- Nothing is committed.

**Checks run:**

| Check | Result |
| --- | --- |
| `pytest tests/unit` | **922 passed** (892 before, plus 30 new) |
| ruff lint and format | Pass |
| strict mypy | Pass, 78 source files |
| `cli_reference --check` | 0 changes |
| `git diff --check` | Clean |

No live system was used.

### 20.1 AR5: one ownership module (`src/ai_grid_e2e/ownership.py`, new)

**Interface:**

- **`ReceiptStore(directory, scope, *, label, fields, match)`:** private local
  creation receipts for one scope.
  - The file is `sha256(json(scope)).json`.
  - Records are keyed by server ID and hold only allowlisted string fields.
  - `owned(resource)` requires the `match` fields to agree.
  - `record()` writes allowlisted strings only.
  - `discard()` removes a record.
  - `locked()` takes the per-scope lock and re-reads under it.
  - Invalid files fail closed.
- **`OwnershipMarker(kind, location)`:** `stamp()` writes a random
  `ag-<kind>:<32 hex>` token; `token()` and `owns()` read and recognize it. There
  are two locations, which makes it a real seam:
  - `Annotation(key)`: a CPA `metadata.annotations` string;
  - `Attribute(key)`: a Keycloak single-valued list attribute.
- **`require_owned(owned, resource, *, allow_unmanaged, evidence)`:** the single
  `--allow-unmanaged` policy. It refuses an unowned target, or returns the standard
  "Unmanaged …" warning when the override is set.

**Adopters (verify each):**

| Before | After |
| --- | --- |
| `api_keys.KeyInventory` class | `api_keys.key_receipts(api, directory)`, a `ReceiptStore` scoped to `(gateway origin, user subject)` that matches id, name, username and subscription. `api_key_cli` uses `with key_receipts(...).locked()`, and `testing/resources.OwnedTestKey` uses it too. |
| `organizations.OrganizationInventory` class | `organizations.organization_receipts(directory, origin)`, matching by id. `apply_organization` uses `inventory.locked()`, `record()` and `discard()`. Unowned removal goes through `require_owned(..., evidence="creation receipt")`. |
| `subscriptions.SUBSCRIPTION_OWNER` plus inline regex and gate | `SUBSCRIPTION_MARKER = OwnershipMarker("subscription", Annotation("ag-owner"))`, with `stamp`/`token`/`owns` and `require_owned`. |
| `models.MODEL_OWNER` plus inline regex and gate | `MODEL_MARKER` (annotation) and `require_owned`. |
| `keycloak/groups.py` inline marker, regex and gate | `GROUP_MARKER = OwnershipMarker("group", Attribute(OWNER))` and `require_owned`. |
| `keycloak/users.USER_OWNER` plus `is_owned` regex and gate | `USER_MARKER = OwnershipMarker("user", Attribute("ag_user_owner"))`. `is_owned` delegates to it, and `require_owned` is used. The user-profile declaration uses `USER_MARKER.key`. |
| `keycloak/removal.py` realm "no inventory" gate | `require_owned(owned is not None, "realm", evidence="ownership inventory")`. |

**Deliberately unchanged (bounded scope):**

- **Realm inventory (`keycloak/ownership.py`)** stays its own record, because it also
  records created-versus-reused and the shared realm. Only its gate moved.
- **Legacy organization receipts** stay: `keycloak/receipts.py`, the realm-removal
  check for legacy organization receipts and realm-owner attributes, and
  `tests/support/legacy_*.py` (about 1,400 lines). They exist only for old
  combined-writer state. **Recommendation:** with no existing resources they can now
  be deleted, as a separate commit (tests in `test_realms`, `test_organizations`,
  `test_identity_contract` and `test_directory_library` use those fixtures).
- **`testing/resources.OwnedTestKey`'s `run.json`** stays: it is the run receipt
  that belongs to A11, which is still deferred.

### 20.2 AR4: one descriptor per resource kind

**New modules:**

- **`src/ai_grid_e2e/resource_kinds.py`:** a frozen `ResourceKind` per kind (Realm,
  Group, User, Organization, Subscription, Model, APIKey, Cluster), with:
  - `kind`, `name`, `plural`;
  - the document `verbs`, `spec` (field → option destination), extra `metadata`,
    `requires` (per verb, `*` for every document) and `empty_lists`;
  - the provider `service` and `named_lookup`;
  - `patchable`, `separate` (fields to patch separately), `protection`, `name_rule`
    and `guard`.
  - Lookups: `by_kind`, `by_name`, `by_service`, and `DOCUMENT_VERBS`.
  - `validate_organization_name` moved here as the Organization `name_rule`.
- **`src/ai_grid_e2e/provider_guards.py`:** the provider-backed checks moved out of
  `provider_resources.py` unchanged (`check_model_placement`, `selector_matches`,
  `cluster_guard`). It adds two adapters with the descriptor's `guard` signature,
  `model_patch_guard` and `cluster_patch_guard`. This avoids an import cycle.
  `provider_resources` re-exports the old names, and `resource_cli` still re-exports
  them.

**Readers migrated (verify each; these were separate tables before):**

| Before | After |
| --- | --- |
| `resource_files.FIELDS`, `VERBS`, the `allowed_metadata` cascade, the User/Group realm rule, five `resource.kind == …` create/remove checks, and the User `groups: []` special case | Descriptor reads, plus one `require_fields(kind, resource, verb)`. `RESOURCE_NAMES` is now derived (still used by `cli_reference`). |
| `patching.FIELDS` and the `service == "Models"` replicas/scaling rule | `prepare(kind, current, patch)` reads `kind.patchable` and `kind.separate`. Note the **signature change**: callers pass a `ResourceKind`, not a service string. |
| `provider_resources.plan_patch` service whitelist and Tenants/Models/Clusters cascade | Generic: `check_protected(kind, id, name)`; `prepare`; when `metadata.name` is in the mask, `kind.name_rule` and protection on the new name; then `kind.guard`. The public signature `plan_patch(provider, service, name, patch)` is unchanged. |
| `provider_resources.catalog_items` `service == "Tenants"` branches | `kind.named_lookup`. |
| `resource_cli.SERVICES` and the `"Tenants"` literals for members | `by_name(args.resource).service`. |
| `catalog_cli.provider_catalog_command` kind→service map and the "organizations" label | `by_name(args.resource)`, with `kind.plural` and `kind.named_lookup`. **The parser now sets `resource=` on the models, subscriptions and organizations read commands** (`cli.py`). |

**Deliberately not migrated (bounded scope):** these tables vary along a different
axis or are presentation.

- Parser wiring and help text (`cli.py`, `realm_cli.py`).
- `command_handlers.HANDLERS`, which dispatches by command, not by resource kind.
- `audit.py:105-116`'s verb/kind pattern for slash-containing names. `audit` is a
  low-level module and must not depend on domain descriptors.
- `catalog_cli.print_catalog`'s per-service column layout.

A new test cross-checks every descriptor against the real parser, so the
descriptors and the parser cannot silently drift.

### 20.3 Behaviour changes to check

1. **User marker value** changes from `ag:<hex>` to `ag-user:<hex>`, so every marker
   now shares one format. This is safe only because no users exist yet, as the user
   stated.
2. **Organization receipt files** change their path hash (`sha256(json([origin]))`)
   and record shape (`{"id","name"}` instead of `{"name","created": true}`).
3. **Unified refusal message:** "<Kind> has no utility ownership marker; refusing
   without the allow-unmanaged override (--allow-unmanaged)." Organizations say
   "creation receipt"; realms say "ownership inventory". Existing `match=`
   assertions still pass.
4. **Warnings:** the model "unmanaged" warning text now uses the shared wording.
   Unowned organization removal with the override now adds `summary["warnings"]`,
   which it did not before.
5. **Model apply** merges the marker into existing annotations instead of replacing
   the annotations dict.
6. **`plan_patch` ordering:** protection on the current ID and name is checked
   before `prepare` (the ID check used to come after). The name rule now runs only
   when `metadata.name` is patched.
7. **`-f` required-field messages** are generic, for example "Subscription create
   requires metadata.organization and spec.groups." They list exactly the missing
   paths.
8. **Read commands:** the parser sets a `resource` default on three read commands.
   Audit and replay should be unaffected.

### 20.4 Suggested verification

- Read the diff for `ownership.py`, `resource_kinds.py`, `provider_guards.py`,
  `provider_resources.py`, `resource_files.py` and `patching.py`.
- Confirm each "Before → After" row above. Check particularly that every removal
  path still refuses an unowned target by default, and that protected and invalid
  organization renames are still refused.
- Re-run the suite, and review the two new test files:
  - `tests/unit/test_ownership.py`: scope isolation, matched fields, lock and reload,
    fail-closed files, marker kinds and single-valued attributes, and the policy
    messages;
  - `tests/unit/test_resource_kinds.py`: descriptor ↔ parser consistency, unique
    lookups, patchable kinds having services, separate-field refusal,
    protected/invalid rename refusal, and the no-rename path.
- Decide whether to delete the legacy receipts and fixtures now (§20.1).

---

## 21. Tenth pass: Sol's independent verification of section 20 (2026-11-09)

**State:**

- My AR4/AR5 change is committed as `38418b2`.
- Sol's verification and fixes ("Independent verification of Opus section 20" in
  `review-by-sol.md`) are **uncommitted** on top of it: 28 files, +343/−42.

**Re-run here:**

| Check | Result |
| --- | --- |
| `pytest tests/unit` | **944 passed** |
| ruff lint and format | Pass |
| strict mypy | Pass, 78 files |
| `cli_reference --check` | 0 changes |
| `git diff --check` | Clean |

### 21.1 Defects Sol found in my AR4/AR5 code (conceded)

| Finding | Verdict | Verified fix |
| --- | --- | --- |
| **Incomplete receipts could authorize removal** | **Conceded; a real bug, and the most serious one.** `ReceiptStore.owned()` compared only the `match` fields *present in the record*, and `record()` silently dropped non-string fields. A receipt holding only `id` would therefore count any resource with that ID as owned, which defeats the name/subscription check for API keys. | `match` fields are now **mandatory**: they are checked on load, required on `record()`, and required in `owned()`. The optional `username` moved to `optional_match`, because it isn't known until readback. A later minimal recovery record now merges with the earlier metadata instead of replacing it (`ownership.py`, `api_keys.key_receipts`). |
| **`records` exposed mutable inner dicts** | **Conceded.** | Each record is wrapped in its own `MappingProxyType`. |
| **Frozen `ResourceKind` held mutable dicts** | **Conceded.** I noticed the descriptors were unhashable while writing the tests and didn't follow through. A caller could edit the global patch allowlists. | `__post_init__` copies and freezes every mapping and collection; there is a regression test. |
| `record()`/`discard()` changed memory before writing | **Agree.** A failed write left the object claiming ownership it hadn't saved. | The new state is written first, then swapped in. |
| Malformed annotation/attribute containers | **Agree.** | Reads treat them as unowned; stamping refuses with a sanitized `AgError`. |

**Lesson for this review:** the ownership module's main job was "missing evidence
means unowned", and my first version got exactly that wrong for partial records.
`test_ownership.py` checked mismatches but not *absent* matched fields. This is the
kind of defect that independent verification exists to catch.

### 21.2 Other findings (verified; they predate my change)

- **`-f` with `--groups-from-keycloak`** was treated as a document field. It is now an
  execution switch, as the resource-file guide says. **Agree.**
- **Organization removal by name didn't check the resolved UUID against protection.**
  Planning now checks the supplied identifier, the resolved name *and* the UUID
  (`organizations.py`). **Agree; a safety fix.**
- **Subscription deletion accepted `True` as a version**, because
  `isinstance(True, int)` is true. It now uses `type(version) is not int`, matching
  models and organizations. **Agree.**
- **V6** is adopted: `UserPatchPlan.state` is now a frozen `UserPatchState` with typed
  fields (`keycloak/users.py:641`). **Closed.**

### 21.3 Dispositions

| Item | Sol | Verdict |
| --- | --- | --- |
| **L1:** delete the legacy receipts and fixtures | Deferred. `test_directory_library.py` and others **provision current user/group/patch tests through `apply_legacy_realm`**, so deleting `tests/support/legacy_*.py` would break coverage of current behaviour. Replace those provisioning fixtures first, then delete the receipt reader and the legacy-only tests together. | **Concede.** My §20.1 said these fixtures exist "only for old combined-writer state". That was wrong: they are also used as setup for current tests. The two-step order is right. The refusal-only legacy check is safe to keep meanwhile. |
| A11 | Still deferred; `run.json` carries run intent, nonce and preexisting IDs that a creation receipt doesn't | **Agree.** |
| V2, V3, A12, CP3 | Unchanged | **Agree.** |

### 21.4 Net position

- **AR4 and AR5:** implemented (`38418b2`) and **independently verified, with fixes**
  (uncommitted). They move to fixed once Sol's fixes are committed.
- **Closed:** V6.
- **Open:**
  - **L1 (Low):** a two-step plan. First replace the `apply_legacy_realm` provisioning
    in current tests with current-contract setup; then delete `keycloak/receipts.py`,
    the realm-removal legacy checks, the legacy-only tests and `tests/support/legacy_*`.
  - V2 and V3: Low, opportunistic.
- **Agreed deferrals:** A11, A9/T1, A12 (deployment, opt-in path only).
- **Accepted limitation:** CP3.

There are no disagreements between the reviews. **Next step:** commit Sol's 28-file
verification pass.

---

## 22. Eleventh pass: two-axis review of `3153098` (ag CLI to-do items) (2026-11-13)

| | |
| --- | --- |
| Scope | `git diff HEAD~1...HEAD`: commit `3153098` "ag: tab completion, realm errors, usage datasource default, model status, org IdP patch" (32 files, +465/−33) |
| Spec | The seven deferred `ag` CLI to-do items: (1) tab completion; (2) run without `uv run`; (3) missing-realm error by name with similar realms; (4) realm NAME column; (5) `provider.usage-datasource` default (flag wins); (6) provider model status columns; (7) `ag patch organization` accepts `spec.identityProvider` (merge, validated, removal refused) |
| Standards | `AGENTS.md`, `docs/cli-maintenance.md`, `docs/audit.md`, `docs/command-identities.md`, `docs/resource-files.md`, `docs/cli/configuration.md`, plus the Fowler smell baseline (heuristic only) |
| Checks run | `python -m ai_grid_e2e.cli_reference --check`: pass, 0 changes. No live environment was used. |

The two axes are reported separately on purpose.

### 22.1 Standards

**Hard violations:** none found. The IdP patch goes through CPA only, and the realm
existence check falls under the approved Keycloak exception. The usage replay pins the
resolved `--datasource`, so replay doesn't depend on configuration (`docs/audit.md`).
The guides and generated reference were updated with the code.

**FS1. IdP/issuer patch classified as non-disruptive — Medium (judgement call)**

- **Evidence:** `provider_guards.organization_patch_guard` returns `False` (not
  disruptive) for a `spec.identityProvider` change. `cluster_patch_guard` flags
  disruptive changes.
- **Impact:** an IdP or issuer change can affect sign-in for every user in the
  organization, but gets no extra confirmation.
- **Recommendation:** decide whether IdP changes are disruptive; if so, return `True`.

**FS2. `provider.usage-datasource` default resolved in the CLI layer — Low**

- **Evidence:** `usage_cli.py` reads `environment.provider.get("usage_datasource")`,
  not `configuration.py` or `Usage.discover`.
- **Impact:** `AGENTS.md` puts environment loading in `configuration.py`. Pytest code
  that calls `Usage.discover` directly won't get the configured default.
- **Recommendation:** resolve the default in the library or configuration layer.

**FS3. Observed CPA behaviour documented as fact — Low**

- **Evidence:** the docs state CPA behaviour seen at backend `cd03b7f` (issuer change
  refused after sign-in, removal refused) without qualification.
- **Impact:** `AGENTS.md` asks to keep observed behaviour separate from behaviour that
  still needs live validation, and to check deployed versions.
- **Recommendation:** label it as observed at that revision.

**FS4. Hint-like error text — Note**

"Similar realms: …" and "Select --datasource (or set provider.usage-datasource)" come
close to the rule against next-step hints. They're acceptable as error diagnostics; no
change recommended.

**FS5. Possible code smells — Low (heuristic)**

- **Mysterious name:** `organization_patch_guard` also rewrites its input
  (`updated["spec"]["identityProvider"] = identity_provider(deepcopy(value), …)`),
  which the other guards don't. Its function-local imports (`deepcopy`,
  `organizations`) suggest a circular import (organizations → resource_kinds →
  provider_guards).
- **Duplicated code:** `[str(item.get("realm")) for item in realms]` appears in both
  `get_realm` and `require_realm`. `require_realm(kc, args.realm)` is called
  separately from three places; it could live in one shared Keycloak connection step.
- **Repeated switches / primitive obsession:** the `if service == "Models" … elif
  "Tenants"` chain in `print_catalog` keeps growing. `enum_label(value, prefix)`
  passes enum prefixes around as plain strings.
- **Divergent change:** one commit makes five unrelated changes.
  `tests/unit/test_cli_followups.py` is a catch-all, and its name doesn't say what it
  covers.
- **Middle man (minor):** `cli.complete()` only wraps
  `argcomplete.autocomplete(parser())`.

### 22.2 Spec

All seven items are implemented. Items 2, 4 and 5 look correct; for item 5, an
explicit `--datasource` still overrides the configured default, and usage still goes
through the CPA Perses relay.

**FP1. IdP patch re-validates the whole merged IdP against the create-time allowlist — Medium**

- **Spec:** item 7, "accepts `spec.identityProvider` (JSON-merge, validated, removal
  refused)".
- **Evidence:** `organization_patch_guard` (`provider_guards.py:115`) passes the
  merged IdP to `identity_provider()`, which rejects any key outside its create-time
  allowlist.
- **Impact:** if CPA's stored IdP from Get has extra fields the server adds (alias,
  providerId or similar), every IdP patch fails with "Invalid CPA IdP fields". The
  tests only use a stored IdP whose fields are all on the allowlist.
- **Recommendation:** validate only the patched keys, or allow fields read back from
  CPA. Check against a live Get response.

**FP2. IdP patch fills defaults into fields the user didn't patch — Medium**

- **Spec:** item 7; `AGENTS.md` "Preserve unrelated fields".
- **Evidence:** `identity_provider()` silently adds defaults (`title`, `enabled`,
  `defaultScopes`, `validateSignature`) to a stored IdP that lacks them.
- **Impact:** a patch can change fields the user never touched.
- **Recommendation:** don't apply creation defaults on the patch path.

**FP3. Missing-realm error not used on the subscription path — Low (unconfirmed)**

- **Spec:** item 3, "report 'Keycloak realm X was not found' with similar realms".
- **Evidence:** covered for `ag get realm`, the directory path (`directory_cli.py:64`)
  and user/group create/remove (`realm_cli.py:360,413`). Not covered for
  `ag create subscription --groups-from-keycloak` in `subscription_cli.py`.
- **Impact:** that path may still show a raw HTTP 404.

**FP4. Model status enum prefixes and docs claim not checked — Low**

- **Spec:** item 6, "provider Connect JSON is camelCase, e.g. `maasMessage`".
- **Evidence:** the code reads `status.maasMessage`, then `status.message`. The
  prefixes `MODEL_STATE_` and `MODEL_MAAS_STATE_` were assumed, not checked against the
  backend proto. The docs state "A model without a subscription reports
  AWAITING_SUBSCRIPTION", which was never checked live.
- **Recommendation:** confirm against the proto or a live `ag list models --as provider`.

**FP5. Tab completion not tried in a real shell — Low**

- **Spec:** item 1.
- **Evidence:** `main()` calls `complete()` only when argv is None and `_ARGCOMPLETE`
  is set. Neither that hook nor the README's `register-python-argcomplete ag ai-grid`
  line (claimed for bash and zsh) has been checked in a real shell.

**FP6. No live validation for any item — Note**

Only offline unit tests (`tests/unit/test_cli_followups.py`) exist. The IdP patch has
not been applied live.

**Additions beyond the spec (minor, defensible; no change recommended):**

- The `MESSAGE` column falls back to `status.message`.
- `docs/users.md` gains a note that `--realm` takes a realm name, not an email domain.
- The datasource error messages now list the available datasources.
- Every user and group command now makes an extra Keycloak realm GET (`require_realm`).

### 22.3 Summary

- **Standards:** no hard violations; 4 judgement calls (FS1–FS4) and 5 possible smells
  (FS5). The worst is FS1, the IdP patch classified as non-disruptive.
- **Spec:** 2 likely defects (FP1, FP2), 3 unverified or partial items (FP3–FP5),
  no live validation (FP6), 4 minor additions. The worst is FP1, which could reject
  every real IdP patch if CPA's stored IdP has extra fields.

---

## 23. Twelfth pass: Sol's response to §22, checked against gitops `main` (2026-11-13)

| | |
| --- | --- |
| Scope | Uncommitted working tree on top of `3153098` (24 files plus new `src/ai_grid_e2e/identity_providers.py`): Sol's fixes and the "Response to Opus section 22" in `review-by-sol.md` |
| Contract reference | **New rule from the user:** this is active development, so product contracts come from `ai-grid-cluster-gitops` **`origin/main`** and the dependency revisions it pins, not from backend `main` or older local checkouts. At review time gitops `main` is `7ab1801` (2026-11-02). `apps/console/application.yaml` pins console/chart `c93b16c` and backend image `sha-1141af0` (`ai-grid-provider-backend` `1141af0`, 2026-10-29). |
| Method | Re-checked each §22 finding and the nine findings from an intermediate review pass. Offline reproductions with small Python snippets for R1, R2, R4 and R6. Read `ai-grid-provider-backend` protos at `1141af0` and `cd03b7f`. The unit suite was not re-run by this pass; nothing was run live. |

### 23.1 Contract finding: the code targets a backend gitops `main` does not deploy

**G1. IdP patch and model-status columns rely on backend `cd03b7f`; gitops `main` deploys `1141af0` — High**

- **Evidence:** Sol's fixes and the docs cite `ai-grid-provider-backend` `cd03b7f`
  (2026-11-12, backend `main`). It is not an ancestor of `1141af0`, the revision gitops
  `main` deploys. At `1141af0`:
  - `proto/ai_grid/v1/tenant_type.proto` has **no `identity_provider` field**. It exists
    only as a proposal in `proto/ai_grid/draft/v1` ("implemented in the fake"), which
    the CLI does not call (`provider.py:75` uses `/ai_grid.v1.{service}/…`). The in-place
    add/change path arrived later (`25d81c0` "add or correct an organization's identity
    provider in place"), as did the "cannot be removed" and "enabled must be true" rules.
  - `ModelStatus` has only `url`, `phase`, `reason`, `message`, `placement` and
    `rollout`. There is no `state`, `maas_state` or `maas_message`, and no
    `MODEL_STATE_*`/`MODEL_MAAS_STATE_*` enums or `AWAITING_SUBSCRIPTION`.
- **Impact:**
  - **Item 7:** against the gitops-deployed CPA, `ag patch organization` with
    `spec.identityProvider` targets a field that `ai_grid.v1` doesn't have. The update
    can't do what the preview promises (the outcome — rejection, silent drop or readback
    mismatch — is unverified). The `organization_patch_normalize` add path and the
    removal/`enabled` rules model a contract not yet deployed.
  - **Item 6:** STATE and MAAS are always empty. MESSAGE works only through the
    `status.message` fallback.
  - Sol's FP4 and FS3 responses ("checked against `cd03b7f`") verified the wrong
    reference; FP1's "not a defect against the current contract" rests on it too.
  - The intermediate pass's claim that "local backends refuse add/change" used other
    old checkouts; it is superseded by this finding.
- **Recommendation:** decide whether the CLI targets gitops `main` (then gate or remove
  IdP patching and the STATE/MAAS columns, or report them unsupported when the field is
  absent), or wait until gitops `main` bumps the backend pin past `25d81c0` and
  `cd03b7f`. Docs should cite the gitops commit and the pinned backend revision.

### 23.2 Status of §22 findings and the intermediate pass

| Finding | Verdict |
| --- | --- |
| FS1 IdP change non-disruptive | **Open (user decision).** Only a preview warning (`ResourceKind.impact`) was added; see R3. |
| FS2 datasource default in CLI | **Fixed.** `Usage.discover(..., environment=)` applies flag → config → only datasource. |
| FS3 observed behaviour stated as fact | **Reopened.** Docs now qualify the claims but cite `cd03b7f`, not the gitops-deployed `1141af0` (G1). |
| FS4 hint-like errors | Agreed; no change. |
| FS5 smells | **Mostly fixed:** guard side effect and import cycle removed (`identity_providers.py`), realm-name list built once, catch-all test file split (all tests moved, none lost). Kept with reasons: three `require_realm` callers, `print_catalog` switch, `complete()` seam — accepted. |
| FP1 create-time allowlist | **Fixed** (only patched keys are checked); its premise depends on G1. |
| FP2 defaults in unpatched fields | **Fixed for unpatched fields**, but introduced R1. |
| FP3 subscription realm 404 | **Fixed**, but introduced R7. |
| FP4 enum prefixes | **Reopened (G1):** checked against `cd03b7f`; the fields don't exist at `1141af0`. |
| FP5 completion | **Fixed for bash** (real `bash -i` check); zsh not checked, README says so. |
| FP6 live validation | **Partly done:** read-only checks on `grid-1112` (realm NAME column, missing-realm error, datasource handling). IdP patch and model columns not run live. |

### 23.3 Defects in the new code

**R1. Nulling a CPA-defaulted IdP field fails readback after a successful save — Medium**
(`provider_guards.py:128`; reproduced offline)

A changed IdP is sent as merged. `{"config":{"defaultScopes":null}}` (likewise `title`,
`enabled`, `validateSignature`) sends the IdP without the field; CPA stores its default;
`verify_patch` compares `None` with the stored value and raises "Saved patch fields
differ" after the change was saved. CPA also trims strings, so `""`/whitespace values fail
readback the same way; on the add path `with_create_defaults` uses `setdefault`, so
`title: ""` passes through. *Fix:* apply CPA's normalization (defaults for nulled fields,
trimming) to the merged IdP before sending, or compare after normalization.

**R2. Non-string URL values crash with a traceback — Medium**
(`identity_providers.py:60`; reproduced offline)

Optional `userInfoUrl`/`logoutUrl` aren't type-checked: `"userInfoUrl": 123` reaches
`urlsplit(123)` → `AttributeError: 'int' object has no attribute 'decode'`. *Fix:* require
strings before parsing and raise `AgError`.

**R3. Organization sign-in changes apply without exact-target confirmation — Medium (FS1, user decision)**
(`resource_cli.py:94`)

`disruptive` is hard-wired to `Confirmation("cluster", …)`/`--confirm-cluster`, so the fix
added a non-blocking preview warning. An unattended `--apply` can replace the IdP with no
exact-target check. `AGENTS.md`: "Destructive actions require a reviewed plan, explicit
application and exact-target confirmation." *Fix if confirmation is wanted:* take the
confirmation target from the resource kind (e.g. `--confirm-organization`) and let the
organization guard return `True`.

**R4. Empty IdP patch misreported — Low** (`provider_guards.py:129`; reproduced offline)

On an organization without an IdP, `{}` or `null` gives "cannot be removed; change it
instead". On one with an IdP, `{}` sends an unchanged Update, shows the sign-in warning and
bumps the version. *Fix:* treat an empty/no-op IdP patch as "nothing to change" or an
incomplete IdP.

**R5. Local validation accepts values CPA rejects — Low** (`identity_providers.py:51`)

`validate()` checks only required strings and URLs: `enabled: false`, non-string
`title`/`description` and non-boolean `validateSignature` pass the preview. (The
`enabled must be true` rule is itself a `cd03b7f` rule; see G1.)

**R6. `{"config": null}` gives an unrelated error — Low** (`identity_providers.py:53`; reproduced offline)

The error is "provide Secret references, never secret values" (or "cannot be removed" for
a config-only IdP). *Fix:* say that `config` is required and name the missing fields.

**R7. Group discovery makes extra Keycloak reads and needs more permission — Low**
(`keycloak/subscription_groups.py:23`)

Every `--groups-from-keycloak` run now GETs the shared realm, and the selected realm
twice (`require_realm`, then line 57). A narrowly scoped directory reader now also needs to
GET the platform-owned `saas` realm root. *Fix:* call `require_realm` only on the error
path (`len(candidates) != 1`) and map a 404 on the shared-realm IdP call to the
missing-realm message.

**R8. Redundant `deepcopy` in `OrganizationOptions.desired` — Low** (`organizations.py:44`)

`identity_provider` already deep-copies; drop the function-local import and copy.

**R9. Third copy of the environment-YAML test builder — Low** (`tests/unit/test_usage.py:411`)

Duplicates `test_environment.py:write_environment` and the `test_configuration.py`
`environment_file` fixture. *Fix:* one parameterized builder in `tests/unit/conftest.py`.

### 23.4 Other observations

- Sol's response says the fixes are uncommitted "on `main`"; the working tree is indeed on
  `main` now, while the earlier Grid test work was on `test-branch`. Worth confirming that
  is intended before committing.
- Sol reports 1056 unit tests passing, ruff/mypy clean and a fresh CLI reference; this pass
  did not re-run them.

### 23.5 Net position

- **Blocking:** G1. Decide the target contract first; it determines whether R1, R4–R6 and
  the item-6 columns matter at all against the deployed backend.
- **Then:** R1 and R2 (if the IdP patch stays), and the R3/FS1 confirmation decision.
- **Low:** R4–R9.
- **Fixed:** FS2, FP1, FP2, FP3, FP5 (bash), most of FS5.

### 23.6 Update: contract reference clarified by the user (2026-11-13)

The user is keeping the working-tree changes and confirmed the contract reference is
**gitops `main` plus the open PRs on top of it**, because they are coming in:

- `ai-grid-cluster-gitops` `main` + [PR #294](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/pull/294)
  ("fix(keycloak): isolate tenant user identities", head `041d20c`). It changes the
  Keycloak `saas` realm, the example company IdP realms, the sync script and the
  identity smoke tests. It does **not** change the console/backend pin in
  `apps/console/application.yaml`.
- `ai-grid-provider-backend` [PR #86](https://github.com/ai-grid-cloud/ai-grid-provider-backend/pull/86)
  ("Harden user id implementation", head `7e848ea`), based on backend `main` `cd03b7f`.
  It contains `1141af0`, `25d81c0` and `cd03b7f`. It adds `TenantMember.preferred_username`
  and broker-login/identity-isolation changes; `internal/servers/identity_provider.go`
  (IdP normalization and the `enabled must be true` rule) is unchanged from `cd03b7f`.

**Effect on this section:**

| Finding | Revised verdict |
| --- | --- |
| G1 | **Resolved by the user's decision.** Against `cd03b7f` + PR #86, `ai_grid.v1` has `Tenant.identity_provider`, the in-place add/change path, `ModelStatus.state`/`maas_state`/`maas_message` and `MODEL_MAAS_STATE_AWAITING_SUBSCRIPTION`. Item 6 and item 7 target the right contract. Residual note: gitops `main`'s console pin still names backend `1141af0`, so an environment built from gitops `main` alone (without the newer backend image) lacks these fields; confirm the backend image on the target cluster before a live run. |
| FS3 | **Fixed, with a citation tweak:** citing `cd03b7f` is right; docs should also name PR #86/#294 as the reference while they're open. |
| FP4 | **Fixed** against the clarified reference (`MODEL_STATE_*`, `MODEL_MAAS_STATE_*`, `AWAITING_SUBSCRIPTION` all present); live check still pending (no models on `grid-1112`). |
| FP1 | Premise holds against the clarified reference; stays **Fixed**. |
| R1, R4, R5 | **Unchanged.** They depend on `normalizeIdentityProvider` at `cd03b7f`, which PR #86 doesn't change. |
| R2, R3, R6–R9 | Unchanged; independent of the backend revision. |

**Follow-up (not reviewed here):** gitops PR #294 changes the `saas` realm and the example
company IdP realms (identity isolation, broker first login, generated local usernames).
Realm and user provisioning (`ag create realm`, `ag create user`) and the tenant
login helpers should be re-checked against it.

**Revised net position:** G1 closed. Next: R1 and R2, then the R3/FS1 confirmation
decision; R4–R9 are Low. Then re-check the Keycloak utilities against gitops PR #294.

---

## 24. Thirteenth pass: Sol's §23 fixes and adoption of gitops PR #294 / backend PR #86 (2026-11-13)

| | |
| --- | --- |
| Scope | Working tree on `main` on top of `3153098`: Sol's "Response to Opus section 23" plus this pass's adoption changes |
| Contract reference | `ai-grid-cluster-gitops` **upstream** `main` `aefbaa3` (2026-11-13) + [PR #294](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/pull/294) head `041d20c`; `ai-grid-provider-backend` `main` `cd03b7f` + [PR #86](https://github.com/ai-grid-cloud/ai-grid-provider-backend/pull/86) head `7e848ea`. Both PRs open. |
| Checks run | `ruff check` and `ruff format --check` (254 files), strict `mypy` (74 files), `cli_reference --check` (0 changes), `git diff --check`: pass. `pytest tests/unit`: **1080 passed**. Nothing live. |

### 24.1 Correction to §23.1 (G1)

§23.1 read `origin/main` of the sibling checkout. That remote is the user's **fork**
(`rareddy/ai-grid-cluster-gitops`, `7ab1801`, 2026-11-02); the upstream remote is
`upstream`. Upstream `main` (`aefbaa3`) already pins console `5d490c8` and backend
`sha-cd03b7f`. G1 was therefore a stale-fork artefact, not a contract gap: upstream
`main` alone already carries `Tenant.identity_provider` and the model status fields.
The user's coordinated `nov12` branch (`595a1e2`) pins backend PR #86 `7e848ea`.

### 24.2 Sol's §23 fixes, verified

| Finding | Verdict |
| --- | --- |
| R1 | **Fixed.** Only supplied fields are normalized; null resets and trimmed strings survive apply/readback. The test fake (`NormalizingCatalog`) matches backend `normalizeIdentityProvider` (title → org name, `enabled`/`validateSignature` → true, empty `defaultScopes` → `openid profile email`, Unicode/BOM trim). |
| R2 | **Fixed.** Type checks run before URL parsing; parser errors are sanitized. |
| R3 / FS1 | **Open — user decision.** Preview warning only; no exact-target confirmation. |
| R4 | **Fixed.** Empty and unchanged IdP patches are refused before Update. |
| R5 | **Fixed.** `enabled: false`, non-string strings and non-boolean `validateSignature` are refused at preview. |
| R6 | **Fixed.** Missing config names the required fields. |
| R7 | **Fixed.** Successful discovery reads neither the shared realm root nor the company realm twice. |
| R8 | **Fixed.** |
| R9 | **Not adopted, accepted.** Builders have different interfaces; no defect. |
| K1 | **Done (static)**; see §24.3. Live sign-in still pending. |

### 24.3 PR #294 / #86 contract against `ag`

| Contract change | `ag` status |
| --- | --- |
| Company `saas-broker` client links `profile` and `email` default client scopes (example realms) | **Already adopted:** `ag create realm` creates them and refuses an existing broker without them (`keycloak/company.py`). |
| MaaS policy subjects are organization-qualified groups (`<org_id>/<group>`) | **Already adopted:** subscriptions send bare token groups; CPA writes qualified subjects (`test_flat_token_groups_keep_organization_qualified_policy_subjects`). |
| Backend adds broker mappers "AI Grid local username" (`oidc-username-idp-mapper`, `${UUID}`, LOCAL, IMPORT) and "AI Grid preferred username" (`preferred_username` → `maas_preferred_username`) | **Compatible; regression added.** `validate_broker` matches mappers by name/claim/attribute, so the new ones don't conflict. New test `test_flat_broker_accepts_backend_username_and_profile_mappers` runs group discovery and user creation with all six mappers. |
| Backend `normalizeIdentityProvider`: `jwksUrl` required only while `validateSignature` is true | **Changed this pass.** `identity_providers.validate` required `jwksUrl` unconditionally; now it follows CPA. Test `test_jwks_url_is_required_only_while_signatures_are_validated`. |
| Broker username becomes a generated UUID; `iss`+`sub` identify the user; first broker login requires a unique local account; `saas` profile requires email/first/last name | **Documented** in `docs/users.md` ("Shared broker behavior at first sign-in"): supply `--email`, `--first-name`, `--last-name` for automated-login users; stale `saas` accounts block sign-in. The tenant helper already binds `sub`, not the username. No code change. |
| Usage `user_id` = URL-safe Base64 of JSON `[identity_issuer, subject]`; `organization_id`/`user_id` promoted stream labels | **Documented** in `docs/usage.md` ("User identity in records"). `--user-id` stays an exact opaque value; the utility doesn't encode/decode it because the JSON serialization is collector-owned. |
| `TenantMember.preferred_username` | No impact: `ag` doesn't read CPA member lists. |
| `saas` realm user-profile component format, sync jobs, token inspector, smoke scripts | Platform-owned; no `ag` impact. |

### 24.4 Remaining

- **R3/FS1:** user decision on exact-target confirmation for IdP patches.
- **Live validation:** fresh-account broker sign-in, repeat sign-in, the IdP patch and
  populated model status columns need a cluster running the PR #86 backend.
- **Possible convenience (not done):** decode `user_id` into issuer/subject in usage
  output once the collector's encoding is published as a contract.

### 24.5 R3/FS1 decided: identity-provider safety stays in the backend (2026-11-13)

**User decision:** IdP changes need protection, but it belongs in CPA, not in the
`ag` client. No `--confirm-organization` is added; preview plus `--apply` and the
existing preview warning remain.

What CPA already enforces (backend `cd03b7f`, unchanged in PR #86 and in backend
`main` `fd10550`):

- **Issuer change after sign-in:** refused with `FailedPrecondition` once any member has
  signed in through the IdP (`refuseIssuerChangeWithLinkedUsers`), the change that
  could let another issuer's user sign in as an existing member.
- **Removal:** refused; the IdP can only be changed in place.
- **Unusable config:** the new config's signing keys are loaded from `jwksUrl` before
  saving (`checkSigningKeys`); on failure the previous IdP and its mappers are restored.
- **Concurrent edits:** optimistic version check and the update `lock` flag.
- **Secret and issuer:** the named Secret must exist and hold the client secret; the
  issuer must match the one its discovery document names.

Not covered, and **not bugs**:

- **Issuer change before anyone signed in:** intentional. The backend comment says a
  wrong issuer lets nobody sign in, so it has no linked users and must stay
  correctable; this is the "correct in place" path from backend PR #85.
- **Valid but wrong client ID or client secret value:** only a real sign-in (an
  authorization-code exchange with a user) can prove the client credentials, so the
  backend can't detect it at save time. Live sign-in validation covers it.

No open backend PR or issue adds more IdP-update safeguards (checked 2026-11-13; only
PR #86 is open).

---

## Response log (fix or rebuttal)

Fill in a row when acting on a finding. Use **Status**: `Open` · `Accepted` ·
`Fixed (commit)` · `Rebutted` · `Deferred`. For a rebuttal, give the reasoning or the
context the reviewer was missing. Updated 2026-11-09 after `review-by-sol.md`; see §9–§21.

| ID | Severity | Status | Owner | Notes / rebuttal |
| --- | --- | --- | --- | --- |
| S1 | High | Closed (3e2d157) | user | Baseline committed; verified in §13.1 |
| A1 | Medium | Fixed (3e2d157) | Sol | Provider, directory and tenant access modules plus pure `load_environment(path, context)`; follow-ups in Q2–Q4 |
| A2 | Medium | Fixed (partial) | Sol | Neutral hierarchy/config field metadata; not every remaining generic domain guard has a specialized category. Full rationale in Sol complete reassessment |
| A3 | High | Fixed (3e2d157) | Sol | `ApiResponse` + `request_raw` on provider/tenant; verified |
| A4 | High | Fixed (3e2d157) | Sol | Legacy writers moved to `tests/support/`; dead `connect_to_grid` CLI branch removed (verified) |
| A5 | Medium | Rebutted — accepted | Sol | Live browser per identity is a user decision; idle and lease bounds added and verified |
| A6 | Medium | Fixed (3e2d157) | Sol | `cli.py` 1,122 → 270 lines via Q5; replay/consent stay resource-specific (accepted) |
| A7 | Medium | Fixed (3e2d157) | Sol | Shared policy/example plus connection-scoped library activation and immutable snapshots; P1 regressions added |
| A8 | Medium | Rebutted — accepted | Sol | Raw clients cover negative probes; blanket `--validate=false` withdrawn |
| A9 | Medium | Fixed (partial) | Sol | Frozen provider/directory targets, typed tenant mapping and subscription views; native CPA documents await versioned schemas |
| A10 | Low | Rebutted — accepted | Sol | Protocols differ; generic paginator withdrawn |
| A11 | Medium | Deferred | Sol | Smoke key isolation implemented; shared AG_RUN_ID marker/receipt migration remains unimplemented. Trigger and full rationale in Sol complete reassessment |
| A12 | Low (was Medium) | Fixed in code; deployment pending for opt-in only | Sol | Default subscription path never touches Keycloak; only `--groups-from-keycloak` needs the limited read account (§18.2) |
| B1 | High | Fixed (3e2d157) | Sol | Verified via `--help` |
| B2 | Medium | Fixed (3e2d157) | Sol | Verified via `--help` |
| B3 | High | Fixed (3e2d157) | Sol | Neutral message + `--debug`/`AG_DEBUG=1` |
| B4 | Medium | Fixed (3e2d157) | Sol |  |
| B5 | Medium | Fixed (3e2d157) | Sol |  |
| B6 | Low | Fixed (3e2d157) | Sol | `private_files.locked_file` uses flock |
| B7 | Low | Fixed (3e2d157) | Sol | No production control-flow assertions remain; explicit broker/browser errors |
| B8 | Medium | Fixed (partial) — accepted | Sol | `-o` honored; `-o name`/`yaml` suggested later (Low) |
| T1 | High | Deferred | Sol | API/UI smoke and opt-in Jenkins stages implemented; versioned schemas and successful live execution still pending |
| T2 | Medium | Fixed (3e2d157) | Sol | Shared fakes/conftest and pinned importlib mode; see latest Sol validation snapshot |
| T3 | Medium | Fixed (partial) — accepted | Sol |  |
| T4 | Medium | Fixed (partial) — accepted | Sol | Follows A4 |
| T5 | Low | Fixed (3e2d157) | Sol | pytest-cov + pytest-timeout (600 s), coverage XML in Jenkins; scoped teardown instead of global logout (accepted) |
| D1 | Medium | Rebutted — accepted | Sol | User asked for the full README walkthrough |
| D2 | Low | Fixed (3e2d157) | Sol | `docs/adr/` |
| D3 | Low | Fixed (3e2d157) | Sol | Markdown templates plus parser-derived reference; generated pages refreshed and checked |
| D4 | Low | Fixed (partial) — accepted | Sol |  |
| D5 | Low | Rebutted — accepted | Sol | User asked for decisions in AGENTS.md |
| P1 | Medium | Fixed (3e2d157) | Sol | Factories scope `environment.protected`; covered by `test_library_access.py` |
| Q1 | Medium | Fixed (3e2d157) | Sol | `connections.py`; TLS/client only there. See R3 for the proxy side effect |
| Q2 | Medium | Fixed (3e2d157) | Sol | `ProviderTarget`/`DirectoryTarget`, `TenantTarget` TypedDict; `(client, warnings)` kept (conceded) |
| Q3 | Medium | Fixed (3e2d157) | Sol | Config-field errors with `field=`; CLI-mode switches removed; resolver `ExitStack` kept for kubeconfig lifetime (conceded) |
| Q4 | Medium | Fixed (3e2d157) | Sol | Single resolution with cached target; residue in R2 |
| Q5 | Medium | Fixed (3e2d157) | Sol | `cli_support`/`realm_cli`/`directory_cli`; AST layering test |
| Q6 | Low-Medium | Fixed (3e2d157) | Sol | `rendering.table` + `TenantAPI.subscription_views()`; mutation summaries stay specific (accepted) |
| Q7 | Low-Medium | Fixed (3e2d157) | Sol | `private_files.py` + `AG_STATE_DIR`/`secrets_root`; default unchanged for compatibility (accepted) |
| Q8 | Low | Fixed (3e2d157) | Sol | `inference.build_chat_request` shared |
| Q9 | Low | Fixed (3e2d157) | Sol | `cluster_discovery.py` |
| Q10 | Low | Fixed (3e2d157) | Sol | Accepted restraint |
| R1 | High | Closed (3e2d157) | user | Baseline committed; no private paths or secrets tracked (§13.1) |
| R2 | Low | Fixed (uncommitted) | Sol | Immutable `Invocation`; 0 writes to `args` (§17.1); shape residue V2 |
| R3 | Medium | Fixed in code (uncommitted); live proxy validation pending | Sol | `network.NetworkPolicy` for HTTPX and Playwright (§17.1) |
| CS1 | Medium | Fixed (uncommitted) | Sol | `confirm_target` prompts only with `--interactive` (§17.1) |
| CS2 | Low | Fixed (uncommitted) | Sol | Gateway prompt via `configuration.resolve_gateway` |
| CS3 | Low-Medium | Fixed (uncommitted) | Sol | Shared tenant replay helper |
| CS4 | Low | Fixed (uncommitted) | Sol | `ask_yes_no`/`confirm_apply`; resource-specific sequencing kept (accepted) |
| CS5 | Low-Medium | Fixed (uncommitted) | Sol | Audit allowlist derived from parser actions |
| CS6 | Low | Fixed (uncommitted) | Sol | First sanitized cause kept in the receipt |
| CP1 | Medium | Resolved by existing user instruction | Sol | Explicit tenant/inference opt-out was already authorized; no repeat confirmation requested (V4). |
| CP2 | High | Fixed (uncommitted) | Sol | New and old organization names validated and protection-checked (§17.1) |
| CP3 | Low | Accepted limitation | Sol | Keycloak-only dependency model kept; guide documents the window (agreed) |
| SR1 | High | Fixed in working tree | Sol | Capacity eligibility loss is checked alongside selector membership; focused disable/remove-label/role regressions |
| SR2 | High | Fixed in working tree | Sol | Post-response audit errors surface only after durable key/receipt storage; pre-request audit failures still prevent POST |
| SR3 | Medium | Fixed in working tree | Sol | Key/organization inventories use strict private reads, record validation and shared atomic writes |
| SR4 | Medium | Fixed in working tree | Sol | Organization lifecycle and guarded provider patches exposed as reusable library operations; CLI parity tests |
| AR1 | Strong | Fixed (uncommitted) | Sol | `mutations.run_mutation` used by all 7 mutating adapters (§17.1); residues V1, V3 |
| AR2 | Strong | Fixed (uncommitted) | Sol | `Invocation` + typed `CommandContext` (§17.1); residue V2 |
| AR3 | Strong | Fixed (uncommitted) | Sol | `browser_login` owns sign-in; import cycle removed (§17.1) |
| AR4 | Worth exploring | Fixed (38418b2) + verification fixes uncommitted | Opus / Sol | Descriptors now deep-frozen (§21.1) |
| AR5 | Worth exploring | Fixed (38418b2) + verification fixes uncommitted | Opus / Sol | Required match fields enforced; inner records read-only; write-then-swap (§21.1) |
| AR6 | Strong | Fixed (uncommitted) | Sol | `plan_user_patch`/`apply_user_patch` + `keycloak/inventory.py`; stale-preview re-check added (§19.1) |
| MU1 | — | Rejected — user decision | user | Persona comes from the config file per run; intentional (§16) |
| MU2 | — | Withdrawn | | Out of scope; architecture-level review only (§16) |
| MU3 | — | Rejected — user decision | user | Per-user secret path is not a concern (§16) |
| MU4 | — | Withdrawn | | Out of scope (§16) |
| MU5 | — | Withdrawn | | Out of scope (§16) |
| SR1 | High | Fixed (uncommitted) | Sol | Sol's self-review: capacity withdrawal bypassed active-model guard; reopened B5 and fixed |
| SR2 | High | Fixed (uncommitted) | Sol | One-time key kept when post-response audit fails |
| SR3 | Medium | Fixed (uncommitted) | Sol | Ownership readers through `read_private` with shape checks (completes Q7) |
| SR4 | Medium | Fixed (uncommitted) | Sol | Library-level organization lifecycle and provider patch operations |
| V1 | Low | Fixed (uncommitted) | Sol | `confirm_removal` removed; `mutations.confirm_target` is the only consent implementation |
| V2 | Low | Partially fixed; open (opportunistic) | Sol | Replay reads typed targets; fallthrough retained as compatibility surface |
| V3 | Low | Watch | Sol | No new runner parameters |
| V4 | — | Open — user action | user | Sol will not re-ask (agreed); user may confirm or adjust `AGENTS.md:132`, otherwise it stands as written |
| V5 | — | Closed (d227f86) | user | Previous tree committed; commit the new 23-file pass as one commit |
| I1 | Low | Fixed (uncommitted) | Sol | `cli_support` free of Keycloak imports; layering test enforces it (§19.1) |
| V6 | Low | Fixed (uncommitted) | Sol | Frozen `UserPatchState` with typed fields |
| L1 | Low | Open — two-step | | Replace `apply_legacy_realm` provisioning in current tests first, then delete legacy receipts/fixtures (§21.3) |
| FS1 | Medium | Closed — user decision: backend-owned (§24.5) | user | IdP/issuer patch classified non-disruptive; needs a decision (§22.1) |
| FS2 | Low | Fixed (uncommitted) | Sol | Usage datasource default resolved in CLI, not library/configuration (§22.1) |
| FS3 | Low | Fixed (uncommitted); also cite PR #86/#294 while open | Sol | Observed CPA behaviour (`cd03b7f`) documented as fact (§22.1) |
| FS4 | — | Note | | Hint-like error text acceptable as diagnostics (§22.1) |
| FS5 | Low | Mostly fixed (uncommitted); remainder accepted | Sol | Heuristic smells: guard side effect, duplicated realm lookup, enum-prefix strings, catch-all test file (§22.1) |
| FP1 | Medium | Fixed (uncommitted); premise depends on G1 | Sol | IdP patch re-validates merged IdP against create-time allowlist; check live Get shape (§22.2) |
| FP2 | Medium | Fixed (uncommitted); see R1 | Sol | IdP patch fills creation defaults into unpatched fields (§22.2) |
| FP3 | Low | Fixed (uncommitted); see R7 | Sol | Subscription `--groups-from-keycloak` path may still show raw 404 (§22.2) |
| FP4 | Low | Fixed (uncommitted) against §23.6 reference; live check pending | Sol | Model status enum prefixes and AWAITING_SUBSCRIPTION claim unverified (§22.2) |
| FP5 | Low | Fixed for bash (uncommitted); zsh unchecked | Sol | Tab completion not tried in bash/zsh (§22.2) |
| FP6 | — | Partly done (read-only on grid-1112); IdP patch and model columns pending | Sol | No live run for any to-do item; IdP patch not applied live (§22.2) |
| G1 | High | Withdrawn — read the stale fork `main`; upstream `main` already pins backend `cd03b7f` (§24.1) | | Reference: upstream gitops `main` + PR #294, backend `cd03b7f` + PR #86 |
| R1 | Medium | Fixed (uncommitted) | Sol | Explicit reset/trim normalization; apply/readback regressions. See review-by-sol.md, response to §23. |
| R2 | Medium | Fixed (uncommitted) | Sol | Types checked before parsing; malformed URLs produce sanitized AgError. |
| R3 | Medium | Closed — user decision: backend-owned (§24.5) | user | Existing preview/apply and warning retained; exact-organization consent remains a policy choice. See Sol response to §23. |
| R4 | Low | Fixed (uncommitted) | Sol | Empty/unchanged patches refused; absent-IdP null diagnostic clarified. |
| R5 | Low | Fixed for identified values (uncommitted); `jwksUrl` rule aligned with CPA in §24.3 | Sol / Opus | enabled=true, string fields and boolean validateSignature checked. Backend remains authoritative. |
| R6 | Low | Fixed (uncommitted) | Sol | Required config diagnostic names required OIDC fields. |
| R7 | Low | Fixed in code (uncommitted); live permissions pending | Sol | Realm checks on error paths; limited-reader regression passes without shared-root GET. |
| R8 | Low | Fixed (uncommitted) | Sol | Removed extra copy/local import; validator owns copy. |
| R9 | Low | Deferred with explanation | Sol | Builders have different interfaces/context needs; shared-envelope refactor optional. See response to §23. |
| K1 | — | Static recheck complete; live validation pending | Sol | Company provisioning stays separate; tenant sessions bind sub rather than username. GitOps contract/input checks pass; fresh-account and repeat sign-in acceptance pending. |
| PR294 | — | Adopted (uncommitted); live sign-in pending | Opus | Gitops PR #294 / backend PR #86: mapper regression, `jwksUrl` rule, broker and usage-identity docs (§24.3) |
