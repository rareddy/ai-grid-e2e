# Principal-engineer review: ai-grid-e2e

| | |
| --- | --- |
| Reviewer | Claude (Opus 5.5), at the user's request |
| Date | 2026-11-08 |
| Scope | All of `src/`, `tests/`, `docs/`, `README.md`, `AGENTS.md`, `Jenkinsfile`, `pyproject.toml`, `examples/` (working tree; nearly everything is uncommitted) |
| Method | Read the source and docs, ran the full static/test pipeline, and probed the CLI (`--help`, option rejection) to confirm the UX findings. No live environment was used. |
| Follow-on | Sections 1–8 are the original review; line numbers refer to the tree before the response. [Section 9](#9-follow-on-reviewer-response-to-review-by-solmd-2026-11-08) gives verdicts on `review-by-sol.md`; [section 10](#10-second-follow-on-sols-response-to-9-2026-11-08) verifies its follow-up and adds P1; [section 11](#11-third-pass-python-code-quality-after-the-access-layer-refactor-2026-11-09) is a Python code-quality pass (Q1–Q10); [section 12](#12-fourth-pass-sols-complete-reassessment-2026-11-09) verifies Sol's complete reassessment and adds R1–R3; [section 13](#13-fifth-pass-the-baseline-commit-and-sols-12-response-2026-11-09) verifies the baseline commit. The response log reflects all of them. |
| Review frame | The current phase builds the **utility framework**. It has three consumers, all first-class: (1) people doing **manual testing** through the `ag` CLI, which is meant to feel like `kubectl`; (2) unattended **Jenkins/CI** runs; and (3) the **later functional/scenario tests**, which will call the same Python helpers. Product tests are intentionally out of scope for now, so their absence is not a finding. Findings are judged against all three consumers. |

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
| R2 | Accepted, deferred to the next adapter change; it should also cover direct adapter callers, tests, replay values and kubeconfig lifetime | **Agree.** That scope is right and makes the change more precise than my sketch. |
| R3 | Accepted as an open compatibility gap. Sol does not record a direct-only decision, because nothing shows every target network is direct. | **Agree,** with two corrections to my §12 wording that Sol pointed out (below). |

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

## Response log (fix or rebuttal)

Fill in a row when acting on a finding. Use **Status**: `Open` · `Accepted` ·
`Fixed (commit)` · `Rebutted` · `Deferred`. For a rebuttal, give the reasoning or the
context the reviewer was missing. Updated 2026-11-09 after `review-by-sol.md`; see §9–§13.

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
| A12 | Medium | Fixed in code; deployment pending | Sol | Read path requires `AI_GRID_DIRECTORY_READ_TOKEN`/explicit ref, refuses admin fallback; limited account still to be provisioned |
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
| R2 | Low | Accepted — deferred maintenance | Sol | Typed command context when adapters are next touched; no current behavior failure demonstrated |
| R3 | Medium | Accepted — open | Sol | Explicit proxy config for HTTPX + Playwright; `SSL_CERT_FILE` still honored and browser proxy not assumed (§13.2 corrections) |
