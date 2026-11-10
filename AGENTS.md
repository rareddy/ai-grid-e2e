# AI Grid E2E automation

## Purpose

Build a Python test project that verifies AI Grid functionality and complete customer scenarios through the UI. Cover provider admins, tenant admins, and tenant users against a deployed Grid with real backends. Functional checks should run unattended in CI; release scenarios should be repeatable on a clean environment.

This repository contains a Python support package, provisioning and tenant utilities, pytest/tool configuration, and a Jenkins pipeline for static checks and offline utility tests. Additional utilities and product suites follow their detailed requirements. For realm creation, read [the utility guide](docs/create-realm.md) and its source runbook before changing onboarding behavior.

The usage is dual purpose, have kubectl like cli for easy manual testing as well as for general scripting, and use the underlaying functions for pytest based e2e scenarios.

## User decisions and working conventions

This section records settled user guidance, not a conversation transcript. Update it when the user makes or changes a project decision; replace superseded instructions instead of keeping contradictory choices. Distinguish implemented behavior from planned work and pending live validation. Later explicit user instructions take precedence.

### Scope and collaboration

- The shared `saas` realm is owned by platform engineering, outside the company administrator's domain. Treat missing shared identity prerequisites as platform blockers and capture an engineering request; company onboarding instructions and utilities must not require the company administrator to modify `saas`.
- Utility operations must use either the cloud provider admin API or the tenant admin API, with the appropriate identity. Approved direct Keycloak exceptions are realm utilities; user/group create, remove and inventory operations; user patches for enabled state, group membership and broker-role assignment; and read-only subscription group discovery (including the linked realm/IdP and broker-claim checks needed for that lookup). Keycloak is the maintained reference implementation of the customer IdP, not a temporary workaround or a required customer directory. Its provisioning utilities are permanent supported exceptions; no product API is expected to replace customer-directory management. Organization identity must come from CPA; organization lifecycle and subscription writes/removal use CPA only. Keep authentication/session handling, configuration, audit and endpoint discovery as supporting mechanics; do not use them to bypass a missing product operation. Outside these explicit exceptions, report operations missing from both product APIs as unsupported instead of implementing them through lower-level systems. Consult [command identities](docs/command-identities.md#api-boundary-audit) when choosing the API and credentials.
- Develop reusable Python utilities now, with unattended Jenkins execution and later functional/UI scenarios in mind. Add utilities and product test folders when their detailed requirements are supplied; avoid speculative scaffolding or unrelated features.
- Product tests call reusable Python functions; keep transport, login, resource lifecycle and browser mechanics in the support package, with fixture composition and shared assertions in the test framework. Add the functional/API path first, then its UI journey. Keep their coverage and results distinct. For the implemented tenant smoke and its prerequisites, read [the smoke run guide](docs/tenant-smoke.md).
- Keep explanations and progress summaries concise. Continue authorized work without repeated permission questions. Ask only for information or approval actually needed; explain any unavoidable approval requirement.
- Resolve routine questions by inspecting the current code, configuration and referenced notes. For documentation, validation normally means checking the current setup, not provisioning or extensively changing an environment.
- When asked for an executable example with real values, obtain them from configuration or verified environment information. Identify prerequisites that are missing instead of inventing values or claiming a live run passed.

### CLI, configuration and local files

- Use the kubectl-style `ag VERB RESOURCE` CLI; retain `ai-grid` as its existing alias. Provide reusable Python helpers beneath commands so later tests can call the same operations.
- Keep CLI output focused on results and necessary diagnostics; record routine TLS/session status in the audit log. Omit automatic next-step hints and suggested follow-up commands from command output and generated reference sections.
- Use `ag patch RESOURCE` for updates, with restricted JSON merge semantics, preview/apply, explicit provider field masks and optimistic locking where supported. Preserve unrelated fields and ownership metadata; verify saved fields without claiming serving convergence. Follow [resource utilities](docs/resource-utilities.md) for supported update fields, inference transport and directory/cluster boundaries.
- Document collection reads as `ag list RESOURCES` and exact reads as `ag get RESOURCE NAME_OR_ID`, for example `ag list organizations` and `ag get organization NAME_OR_ID`. Retain existing read aliases for compatibility.
- Model/subscription reads use `--as provider` for platform inventory and `--as tenant` (default) for tenant-scoped APIs. The selector chooses credentials/API scope, not impersonation; reject options from the other path. Follow [provider inventory](docs/provider-inventory.md) when changing provider reads.
- Use kubeconfig-style YAML with named environments and context names in gitignored `.config/ai-grid.yaml`. Reuse kubeconfig for cluster endpoints, trust and cluster access. Represent hub, multiple ingress nodes and inference nodes explicitly; infer deployment endpoints and redirect URLs where reliable, then ask only for missing or ambiguous inputs.
- Use ordinary flags for individual commands and kubectl-style `-f`/`--filename` YAML/JSON resource documents (`apiVersion`, `kind`, `metadata`, `spec`) for supported lifecycle/exact-read operations. Keep shared configuration, execution switches and deletion confirmations outside documents. JSON merge patches use `-p`/`--patch-file`; inference retains its native `--request-file`. Do not add per-command JSON flag bags or wrapper result envelopes. Follow [resource files](docs/resource-files.md).
- Automated execution is the default. `--interactive`/`-i` opts into prompts; there is no separate `--non-interactive` flag or automatic interactive mode based on terminal presence. Interactive login offers configured details for confirmation or editing and collects missing inputs. Explicit options override defaults. Preserve destructive-operation confirmation requirements.
- Use simple complete lists for resource/group choices, with no numbering or paging. Group selection offers independent yes/no choices and repeatable command-line options. Populate choices from the environment rather than static additions.
- Keep `.config/`, `.logs/`, `.state/` and `.secrets/` gitignored and private. Configuration, audit, ownership/session metadata and one-time key files have separate purposes; audit logs belong under `.logs/`, not `.config/`. Commit sanitized configuration examples and setup guidance. API-key secret files are preserved by default; explicit `--overwrite-secret-file` permits atomic replacement for a newly minted key, preserving the old file on creation failure. It does not rotate an existing active key or revoke a previous one.
- Audit utility commands and their internal operations with sanitized targets, outcomes and replay arguments. Preserve references needed for replay while excluding credential values, cookies, tokens, API-key secrets and request/response bodies. See [audit rules](docs/audit.md).

### Authentication and browser sessions

- Distinguish cloud provider admin (platform superuser/cluster-admin) from tenant admin (company/domain end user with tenant permissions). Model deployment/removal and subscription creation/removal belong to the cloud provider admin; API keys and inference use the tenant identity. Both identities can get/list models and subscriptions through their respective APIs: provider reads use the platform catalog, while tenant reads use the tenant API and its authorization scope. Select identity, API and scope explicitly; never infer identical visibility from identical resource names. Classify each verb/resource separately using [command identities](docs/command-identities.md); `get/list` does not imply permission to create/remove.
- Keep realm Keycloak provisioning, provider-console and tenant-user credentials separate even when the cloud administrator performs provisioning workflows. Cluster-admin access may discover a public endpoint; tenant operations must authenticate as the selected domain user. Never substitute an administrator credential or fabricated identity header.
- Use the shared authentication/session helper for every browser-backed tenant utility. `ag login` is the explicit login entry point; resource commands can also reuse a verified session or authenticate when configured credentials are available. They do not require a separate prior login command.
- Select users explicitly with named sessions and configured `tenant.identities` entries. Reuse isolated browser sessions across commands, pin them to the verified subject and environment/gateway, and verify identity before operations. Changing users must not silently reuse another user's cookies. List and close sessions through the common session commands.
- Username/password automation uses Python Playwright controlling installed Google Chrome, headlessly by default. Passwords come from environment/Jenkins credential references; interactive mode may collect a password with hidden input. A manually supplied end-user token is an optional alternative, not a prerequisite for automation.
- Configure the trusted Keycloak origin before automated credential entry. Support manual browser federation for Google/MFA and other flows not covered by the controlled Keycloak form adapter. Describe unsupported challenges and missing prerequisites honestly; do not enable password grants or impersonate users to avoid login.
- Document browser installation, trusted endpoints, account preparation, required-action completion, credential bindings and Jenkins cleanup as prerequisites. Automating prerequisite setup is separate future work unless requested. Follow [shared authentication](docs/tenant-authentication.md) and [headless setup](docs/headless-authentication.md).

### Company realms, groups and users

- Organization lifecycle and customer-directory lifecycle are independent. Organization deletion preserves the company realm, users and groups; user/group deletion preserves the CPA organization. Directory membership must neither block organization deletion nor be queried through CPA. Keep subscription, ownership, version, protection and confirmation guards for organization removal.
- Production customers bring their own IdP. Keep customer-directory provisioning separate from Grid organization onboarding and product API operations. Use Keycloak to provision and exercise the reference IdP; onboard an existing external IdP through CPA’s supported identity configuration without requiring creation of a customer Keycloak realm or users. Keep Keycloak-specific provisioning, group discovery and password-form automation scoped to that reference implementation; report unsupported external-IdP flows explicitly rather than assuming equivalent endpoints or forms. See [the identity model](docs/command-identities.md#customer-idp-and-keycloak-reference-implementation).
- Base onboarding changes on current upstream `main` and the latest [Keycloak Admin UI guide](../ai-grid-work-notes/reference/keycloak-company-realm-admin-ui.md), including merged security changes. Recheck existing deployment contracts; older notes and demo configurations may differ.
- Keep realm and organization lifecycle separate. Realm creation prepares the company directory and its confidential `saas-broker` client, native roles/claim mappings, and a private local client-secret export. Realm removal cleans the tracked local export only after confirmed remote deletion; preserve unrelated or changed files. Keep secret bytes out of output/audit and omit trailing newlines for Kubernetes `--from-file`. Organization operations use the CPA `Tenants` API and its OIDC configuration/Secret-reference contract; uploading the broker secret to Kubernetes remains external setup. Preserve realms, LDAP federation and upstream identities during organization operations. See [realm setup](docs/create-realm.md) and [organization utilities](docs/organizations.md). Realm removal refuses active organization/IdP dependencies and never cascades into them. Avoid a fixed dependency on the demo client `tenant-demo`.
- Native company user creation, group selection and broker-role assignment operate within the company realm, independently of Grid organization onboarding. Validate local outgoing mappers and role scope without querying the shared `saas` profile or organization/IdP bindings. Historical organization-JSON transport retains its legacy connection checks; do not treat local provisioning as proof of Grid login or entitlement.
- User/group management, including membership, broker-role assignment and enabled-state patches, is a permanent approved direct Keycloak exception for the reference IdP. Use the selected company realm and separate Keycloak provisioning credentials. Read available directory groups dynamically and assign only selected groups. Do not assume users inherit another realm's directory groups or inject `ai-grid-users`/`ai-grid-admins` as synthetic choices.
- Use the label **AI Grid Tenant User groups** for user group assignment. Keep group membership distinct from the organization administrator role. Default ordinary users to the supported `users` role without an extra role question; use explicit administrator assignment when requested. Follow [groups](docs/groups.md) and [users](docs/users.md).
- Reference-IdP user provisioning marks supplied or existing email addresses verified by default, without a `.test` restriction. Repeating create repairs unverified company accounts and removes only `VERIFY_EMAIL`; preserve passwords, unrelated required actions and grants. Shared broker email trust/verification remains platform-owned and outside the company user operation.

### Resource operations and cleanup

- Start provider subscription creation with the organization name/UUID resolved through CPA. The subscription library accepts explicit group names and uses CPA only. Default CLI creation uses supplied groups or manual interactive entry; only `--groups-from-keycloak` enables the approved read-only discovery/claim checks, with separate directory credentials. Never infer discovery from configured Keycloak settings. Subscription removal requires only CPA. Model inventory and subscription mutations use CPA. Tenant-admin `get/list subscriptions` uses that domain admin's login/session and administered inventory; API-key creation uses personal eligible subscriptions. Neither tenant operation uses provider or cluster-admin credentials. See [provider subscriptions](docs/subscriptions.md) and [tenant inventory](docs/tenant-subscriptions.md).
- Create/remove API keys as the selected end user through the supported backend API after user authentication. Assign one eligible subscription to each key; its model access and token limits come from that subscription. Key creation/removal preserves the subscription. Keep the one-time key secret private and ownership scoped to the authenticated user. Use the backend for utility operations; the UI journey under test still performs its required UI actions. See [API keys](docs/api-keys.md).
- Inference (`ag query`) must be completely UI-free: send API-key-authenticated requests directly to the configured tenant gateway with the model ID in the body. It must require neither the UI extra nor browser login, SSO tokens or tenant sessions, including for endpoint discovery. Read only gateway/TLS settings from configuration; interactive mode may collect a missing URL. Keep API-key creation authentication separate from using the issued key.
- Usage-log summaries and record reads use the CPA console's authenticated Perses relay with provider credentials. `ag get usage` lists records directly; `--summary` requests aggregates, without a `--view` selector. Discover the configured project/datasource through CPA, bound query windows/results and expose truncation; never bypass the console to query Loki directly. Keep recorded-token summaries distinct from billing completeness and inference-spoke attribution. See [usage utilities](docs/usage.md).
- Model lifecycle commands deploy/undeploy models, with eligible inference clusters discovered dynamically and multiple targets supported. Preserve subscriptions referencing a model; surface or block dependencies rather than silently removing them. See [model lifecycle](docs/models.md).
- Pair provisioning operations with ownership-aware cleanup within the requested scope. Remove owned resources, preserve reused/unrelated resources, and retain enough inventory to recover from partial failures. Protect `saas`, `main`, built-in/shared realms and the other configured protected resources.
- Destructive actions require a reviewed plan, explicit application and exact-target confirmation. Support confirmation flags for unattended execution. `--allow-unmanaged` is an explicit ownership exception for supported cleanup, not an administrator-login mode or a bypass of protected targets and dependency checks.

### Documentation and validation

- Every CLI script change must update the relevant guides and the [kubectl-style command reference](docs/cli/README.md). Follow [reference maintenance](docs/cli-maintenance.md): update reviewed behavior/examples in `src/ai_grid_e2e/reference_templates/`, regenerate pages from the parser, include them with the change, and run `python -m ai_grid_e2e.cli_reference --check`. Jenkins enforces freshness; review behavior and prerequisites even when parser options are unchanged.
- Keep end-user Keycloak Admin UI instructions simple, detailed and limited to actions in Keycloak. Keep testing scripts and CLI implementation details in this repository's utility docs. Check step order, references and configuration assumptions before declaring a guide validated.
- Validate integrations against real deployed systems using the intended persona. Offline mocks and local form fixtures can check support code but do not establish a live Grid login or customer scenario. If real credentials/configuration are missing, report that live validation is pending; do not request that passwords be pasted into chat.
- Preserve the existing test plan/research references and case traceability below. Report actual checks separately from prerequisites, intended behavior and unexecuted acceptance cases.

## Start with the existing plan and research

Before adding or changing coverage, read the relevant case and its prerequisites in the [consolidated test plan](../ai-grid-work-notes/reference/ai-grid-test-plan.md), then check the [published P0-to-Jira mapping](../ai-grid-work-notes/reference/ai-grid-test-plan-jira.md). Preserve case IDs, personas, priorities, automation classifications, and open-question references in test metadata or docstrings. The mapping records planned coverage, not execution results.

The supporting material lives in the sibling `ai-grid-work-notes` repository. These are external references, not files owned by this project. If that checkout is unavailable, use the [published test plan](https://docs.google.com/document/d/1RL8B6ZvO0Sj4vjbB3QLxq5jWSvm8XF_KkZTZwifq8WA/edit) and [test epic RHAI-17169](https://redhat.atlassian.net/browse/RHAI-17169), and report any inaccessible prerequisites.

Consult research according to the work:

| When working on | Read in `../ai-grid-work-notes/` |
| --- | --- |
| Release acceptance, scope, or unresolved thresholds | [PM testing requirements](../ai-grid-work-notes/reference/pm-testing-requirements.md) and the plan's owner decisions/open questions |
| Grid topology, component roles, or routing | [AI Grid concepts](../ai-grid-work-notes/reference/ai-grid-concepts.md) and [MaaS ingress architecture](../ai-grid-work-notes/reference/maas-ingress-architecture.md) |
| Provider workflows and supported UI boundaries | [Admin console research](../ai-grid-work-notes/reference/admin-console.md) |
| Implementation ownership, existing tests, or source/version drift | [Code-to-Jira map](../ai-grid-work-notes/reference/code-to-jira-map.md) |
| Login, organizations, claims, or isolation | [Keycloak identity setup](../ai-grid-work-notes/reference/keycloak-identity-setup.md) and [tenant security research](../ai-grid-work-notes/reference/tenant-security-tests.md) |
| Environment access or setup failures | [Cluster access](../ai-grid-work-notes/reference/cluster-access.md), [setup issue index](../ai-grid-work-notes/reference/cluster-setup-jira-candidates.md), and the relevant runbook |
| Recent observations or follow-up investigations | [Work-notes index](../ai-grid-work-notes/INDEX.md) and its dated research notes |

Research describes specific revisions and environments. Check deployed versions and current contracts before turning observations into assertions. Preserve differences between published requirements, owner decisions, and observed behavior. For example, ongoing cluster expansion is owner-requested coverage while the PM 3.6 release scope still excludes it. Keep that distinction explicit.

## Python test architecture

- Use `pytest` as the test runner, Python Playwright with `pytest-playwright` for browser tests, and a Python HTTP client for API checks. Add dependencies and reproducible setup instructions when introducing the framework.
- Keep functional tests in `tests/functional/` and complete journeys in `tests/scenarios/`. Put reusable API/cluster clients and page objects in a Python support package; keep fixture composition in `conftest.py`. Tenant smoke tests now use these paths; add other capability folders with their implemented cases.
- Separate assertions about product behavior from transport, authentication, polling, and UI mechanics. Use typed, focused helpers and page objects for repeated interactions.
- Use fixtures to provision test data, isolate browser contexts by persona, and clean up owned resources even after failures. Each test must run independently; represent a sequential journey as one scenario with explicit steps rather than ordered dependent tests.
- Register pytest markers for priority, UI/API coverage, required capabilities, destructive operations, and shared-service windows. Parallelize only when resource ownership, quota, identities, and topology are isolated.
- Read URLs, cluster contexts, topology aliases, and credentials from configuration/environment or a secret store. Commit a sanitized configuration example when configuration is introduced.
- Document actual install, browser setup, collection, lint, and test commands in `README.md` once implemented; keep dependency and tool settings in `pyproject.toml`.

## Coverage and assertions

Start with the plan's ordered top-use-case sequence and its two smoke checks. Implement the P0 journeys and their negative boundaries before broadening coverage: login, model discovery, subscription/key creation, inference, entitlement denial, quota, organization isolation, routing continuity, failover, usage attribution, and safe lifecycle operations.

- Functional tests may use supported APIs, GitOps, and cluster observations. Full UI scenarios must perform the persona's user-facing actions through the provider console or tenant portal. API setup is appropriate for prerequisites outside the journey; an API shortcut cannot establish that a UI step works.
- Use real backend services for Grid E2E acceptance. Mocks can verify support code locally, but cannot establish a customer journey passed.
- Assert user-visible outcomes and the relevant backend effects. A console success message or accepted operation alone does not establish convergence, routing withdrawal, or cleanup completion.
- Verify serving-spoke attribution with headers, traces, or provider logs for routing, failover, and pinning. Denial requires both refusal and evidence that no inference backend executed the request.
- Validate inference protocol, access, streaming where required, and destination; judge generated text only for the response contract, not answer quality.
- Preserve the plan's token-quota semantics and exclusions. Use agreed timeouts and error budgets; report missing contracts as gaps instead of inventing acceptance thresholds.
- Record an unmet environment prerequisite as blocked with its reason. Preserve expected product-gap failures as such. Use tracked, narrowly scoped expected failures only when justified; missing capabilities and unresolved `OQ-*` outcomes cannot be reported as passes.

## Browser tools, MCP servers, and skills

Playwright is the default for committed, repeatable browser automation. Chrome browser plugins, Chrome DevTools, Playwright MCP, and other browser tools are welcome for exploring workflows, inspecting accessibility/DOM state, reproducing defects, and collecting diagnostics. Convert exploratory findings into Python tests that can run headlessly in CI.

Before work that needs unavailable capabilities, identify and add the needed MCP servers, browser extensions/plugins, and agent skills through the environment's supported setup process. Document their purpose, installation/configuration, and required access in the README without credentials. In particular:

- Add a Playwright MCP server or Chrome DevTools/browser connector when interactive agent-driven browser inspection is needed; install the matching browser/extension if required by that connector.
- Add a Kubernetes/OpenShift MCP server when structured cluster inspection is useful; the existing [Kubernetes MCP notes](../ai-grid-work-notes/reference/kubernetes-mcp.md) provide environment context. Explicit-context `oc`/`kubectl` commands remain suitable alternatives.
- Add or enable relevant Playwright E2E, QA, test-plan, and diagnosis skills as needed. Skills guide the agent; MCP servers expose tools; Python packages and browser binaries provide the test runtime. Verify each required capability is available rather than assuming it is installed.

Agent MCP tools and a developer's interactive browser session must not be prerequisites for ordinary CI test execution.

## Reliability, environment ownership, and evidence

- Preflight the target environment and record component versions, image digests/revisions, topology, and supported capabilities. Map the plan's hub/ingress/inference aliases explicitly to actual clusters and verify API-server identity before mutations. The hub is management infrastructure, not a Grid spoke; record any topology deviations.
- Prefix test-owned resources with `qe-` and a unique run identifier. Run isolation checks between test-owned organizations and keep cleanup restricted to the run's ownership inventory.
- Follow the plan's fault boundaries: only designated disposable inference spokes may be disrupted. Shared-service faults marked `SHARED-WINDOW` require an agreed owner window. Protect the hub, last serving ingress, shared data, and unrelated workloads; lifecycle tests run last and distinguish Grid withdrawal from cluster deletion.
- Use bounded condition polling and Playwright's auto-waiting assertions. Prefer accessible roles, labels, and stable test IDs. Fixed sleeps, brittle DOM paths, and broad retries hide failures; retries must retain the first failure and its evidence.
- Keep TLS verification enabled by default and use configured CA trust. User-approved exception: explicit `--insecure` supports tenant/inference test deployments, including unattended runs; audit the choice without a routine CLI warning, and never disable verification as a fallback. Shared `network` configuration selects HTTPX/browser proxies through secret references; follow [common configuration](docs/cli/configuration.md#explicit-proxy-configuration). Keep credentials, JWTs, cookies, API keys, and browser storage state out of source control and test reports. Treat screenshots, traces, videos, and network captures as potentially sensitive; redact or restrict artifacts before sharing.
- Attach case ID/Jira reference, persona, run/build details, expected/actual outcome, timestamps, and sanitized diagnostics to failures. For routing/lifecycle checks, include backend attribution, convergence boundaries, cleanup, and recovery evidence.
- Produce CI-readable results such as JUnit XML and retain useful failure artifacts. Report passed, failed, blocked, skipped, and expected-failure outcomes distinctly, including any manual steps still needed for partially automated cases.

## Shared utility configuration

Use `configuration.py` for common CLI option registration, environment loading and
gateway resolution. Keep authentication in the appropriate persona transport;
inference must remain browser-free. Document common setup in
[shared configuration](docs/cli/configuration.md), with links from command/task
guides. Keep those guides focused on resource-specific requests and behavior.
Regenerate the CLI reference with every parser/configuration change.

## Completing a change

For code changes, run the relevant configured lint/type checks and focused tests, then the affected functional or UI scenario when the environment supports it. For documentation-only changes, check referenced paths and consistency. State which checks ran and which remain blocked. Update coverage traceability and README setup instructions when adding cases, dependencies, or required capabilities; a collected test is not evidence of a successful live run.
