# AI Grid E2E — test grouping and execution plan

Status: **draft for review**, 2026-11-10. No tests are implemented yet. This plan
decides how the P0 cases are grouped into suites, which fixtures each suite owns, and
the order in which suites run. It does not change any case's expected result.

Sources:

- Cases, personas and fixtures: [consolidated test plan](../../ai-grid-work-notes/reference/ai-grid-test-plan.md)
  (published copy: [Google Doc](https://docs.google.com/document/d/1RL8B6ZvO0Sj4vjbB3QLxq5jWSvm8XF_KkZTZwifq8WA/edit)).
- Jira tasks: [P0-to-Jira mapping](../../ai-grid-work-notes/reference/ai-grid-test-plan-jira.md), epic
  [RHAI-17169](https://redhat.atlassian.net/browse/RHAI-17169).
- Release gate: [PM testing requirements](../../ai-grid-work-notes/reference/pm-testing-requirements.md).
- Repository rules: [AGENTS.md](../AGENTS.md), [tests/README.md](README.md).

Case IDs, personas, priorities, automation classes and `OQ-*` tags below are copied
from the test plan. Where this plan departs from the test plan (topology, fixture
names), the departure is called out as a **deviation** and must be recorded in the
test's metadata and results.

## 1. Decisions this plan is built on

Settled with the project owner on 2026-11-10:

| Topic | Decision |
|---|---|
| Scope | P0 cases only (the 41 under RHAI-17169). P1/P2 are out of this plan. |
| Environment changes | Excluded: anything that adds/removes clusters or nodes, cuts networks, or re-provisions the Grid. |
| In-cluster faults | **In scope** as a separate destructive group when they can be scripted with `oc` against test-owned resources: scale a model to zero, delete a grid operator/gateway pod, drain. Run serially, last. |
| Topology | Today: one hub, one ingress spoke, **one** inference spoke. A **second inference spoke is coming**; multi-spoke cases are planned as first-class and are blocked only until it exists. |
| Models | Deployed **once per run** by a setup step and shared read-only. Use `SmolLM2-135M-Instruct` with `cpu=2`, `memory=4Gi`, deployed under two different names so it counts as two models (M1, M2). Response content is not judged. |
| Organizations | Each suite onboards its **own** `qe-` organizations. Realm creation writes the broker client Secret on the hub (`ai-grid-idp-secrets`) and realm removal deletes it. The org-building code must be a reusable helper shared by every suite. |
| Parallelism | Non-destructive suites must be safe to run in parallel because each owns its organizations. Destructive suites run alone. |
| Tenant users | Users come from the suite: each suite's setup creates its personas on the realm it created. They are not pre-declared in `.config/ai-grid.yaml`. |
| Provider users | U-CPA and U-UNKNOWN are defined by the person running the tests in `provider.identities` in `.config/ai-grid.yaml` (added 2026-11-10; see [provider identities](../docs/cli/configuration.md#provider-identities)). |
| API and UI | A case with a user-facing surface gets **two** tests: one entirely through APIs, one through the browser. Browser tests run headless by default; `--headed` (optionally with `--slowmo`) lets a person watch the journey. |
| Serving spoke | Usage-log records carry a cluster identifier (`cluster_name`); use it as the serving-spoke evidence, after G0 confirms it names the inference spoke (see §2.2). |

## 2. Environment setup (do this first)

### 2.1 Topology mapping

The test plan names five clusters. This environment maps them as follows.
Record the actual mapping in every run's results.

| Test-plan alias | This environment | Config cluster name | Notes |
|---|---|---|---|
| `HUB` | rosa-hub (`local-cluster`) | `ai-grid-hub` | Management only; never mutated by tests except the broker Secret and Git catalog (through CPA). |
| `ING` | ing-spoke | `ai-grid-ing-spoke` | Tenant portal, MaaS, front gateway. Non-destructive actions only. |
| `INF-EU` (kept running) | inf-spoke | `ai-grid-inf-spoke` | Only inference spoke today. |
| `INF-APAC` / `INF-NA` (disposable) | **second inference spoke — not yet available** | TBD | Needed for every "two spokes" case. Which spoke is the disposable one is an open question (Q3). |

**Deviations to carry into results:**

- Every cluster is in AWS `us-east-1` (per [cluster access](../../ai-grid-work-notes/reference/cluster-access.md)).
  Region labels in the plan are aliases only; no geography assertion is possible.
- With two inference spokes instead of three, CPA-GIT-06 ("M1 on three spokes, remove
  one") runs as "M1 on two spokes, remove one".

### 2.2 Entry gate (preflight)

From test plan §3. Each item is checked by Group 0 at the start of every run. An unmet
item marks the dependent cases **blocked**, not failed. Status here is what we know from
dated notes; Group 0 re-verifies it.

| Entry-gate item | What we know today | Blocks if unmet |
|---|---|---|
| Versions recorded (OpenShift AI, `maas-api`, `maas-controller`, Grid operator, Praxis gateways, provider console + backend, tenant portal, Argo revision) | Not automated yet. Group 0 records them. | Nothing blocks; results are not valid without it. |
| `ING` and inference spokes enlisted and Active through ACM; hub runs no grid software | Both spokes activated per notes (2026-11-04/06). | All cases. |
| Provider console reachable and signed in | Route answers; sign-in redirects to OpenShift login (notes 2026-11-04). See Q8. | CPA-UI-*, UI parts of G3. |
| Tenant portal reachable | Notes 2026-11-06 report a public certificate hostname mismatch and a header regression (RHAI-21554, workaround applied). Recheck. | All UI scenarios; may require the approved `--insecure` option. |
| Keycloak organizations with `https://redhat.com/maas/orgs` claim; test team may create `qe-` orgs/users/groups/subscriptions | Utilities exist (`ag create realm/user/group/organization/subscription`). | Every suite after G1. |
| Hub usage-log store and spoke forwarding | Provider Usage record visible after a forwarding workaround (notes 2026-11-07). | G7, SEC-01 usage step, UA-01. |
| **Serving-spoke evidence** (OQ-2) | Use the usage-log `cluster_name` field, read through `ag get usage` (provider). Caveat from [usage utilities](../docs/usage.md): `cluster_name` *can* name the ingress/log producer rather than the serving spoke. G0 therefore sends one request for a model that runs only on the inference spoke and checks its record names that spoke, not `ING`. If it names `ING`, this item is unmet and Q1 reopens. Not verified yet: on 2026-11-10 the local hub login had expired, so no records were read. | RT-01, TL-01 cross-spoke part, UA-01 spoke field, RS-01, every "nothing ran on any spoke" denial check. |
| Pinning mechanism (OQ-1) | Not needed: only P1 cases use it. | — |

### 2.3 Run fixtures (built once per run)

| Fixture | Built by | Shape | Teardown |
|---|---|---|---|
| Run ID | Session | `qe-<run-id>`; every test-owned name starts with it. | — |
| `M1` | G1 (`ag deploy model`) | SmolLM2-135M-Instruct, `cpu=2`, `memory=4Gi`, on **all** inference spokes. | Undeployed at end of run (after G10). |
| `M2` | G1 | Same artifact, different deployment name, on **one** inference spoke (the kept-running one). | Undeployed at end of run. |
| Ownership inventory | Session | Records every created realm, Secret, org, subscription, key and model with its owner suite, so cleanup and partial-failure recovery stay in scope. | Cleanup reads it. |

Capacity check: notes from 2026-11-06/07 show the inference workers could fit about two
`2 CPU` model pods. G1 must verify both deployments become Ready before anything else
runs; if they stay Pending, the run stops as **blocked (capacity)**. M3 (unpublished
model) is P1-only and not deployed.

### 2.4 Suite fixtures: the reusable "tenant kit"

Every suite that needs tenants builds them with one shared helper under `tests/support/`.
The helper calls the existing `ai_grid_e2e` functions; it does not reimplement them.

For each organization the kit:

1. Creates a company realm (`ag create realm` function, with `open_broker_secret`), which also writes the owned broker Secret `REALM-broker` on the hub in `ai-grid-idp-secrets` and the organization IdP config used in step 3.
2. (Folded into step 1: there is no separate Secret step.)
3. Onboards the CPA organization (`ag create organization` function).
4. Creates the suite's personas (groups, users, tenant-admin role) **on the realm it just created**, as part of the suite's own setup. Passwords are generated per run and held only in process environment variables (never written to reports or to `.config/`). The kit registers each user as an in-memory tenant identity (username, `password-env`, `login-idp`) so the existing login/session helpers can sign in as them.
5. Creates subscriptions against the run's M1/M2 with the requested limits (`ag create subscription` function), then **waits** until the subscription is delivered and usable (bounded polling; see Q6).
6. On teardown, removes everything it created, in reverse order, even after failures, and leaves unrelated resources alone.

A suite asks for what it needs, for example "org A with users A1, A2, A3, admin TA-A and
`SUB-Standard-A`; org B with B1, TA-B and `SUB-Min-B`". Persona and subscription names
follow test plan §3 with the run/suite prefix added, for example `qe-<run>-ent-org-a`.

**Scope of a kit:** suite-scoped by default. Suites whose tests mutate subscriptions or
group membership (G5, G6) build a kit **per test**, so each test stays independent of the
others' changes. This is slower; see Q6 for timing.

## 3. Groups

Legend: **Today** = runnable with one inference spoke. **INF-2** = waits for the second
inference spoke. API = functional test under `tests/functional/`; UI = journey under
`tests/scenarios/` (Playwright against the real portal/console).

**Two ways for every user-facing step.** Each case whose steps a person would do in the
tenant portal or provider console has an API test **and** a UI test, with the same case
ID and assertions, reported separately. Cases with no user-facing surface (for example
inference calls, cluster checks) are API-only. Per AGENTS.md the API test is built first.
Where the deployed build has no API for a step that the UI offers (or the reverse), that
variant is reported as a **product gap**, not skipped silently.

### Overview and run order

```text
G0 Preflight ──► G1 Run fixtures ──► G2 Smoke ──► ┌ G3 Onboarding & sign-in ┐
  (gate)          (models)          (gate)        │ G4 Entitlement & isol.  │
                                                  │ G5 Access changes       │  parallel-safe
                                                  │ G6 Routing & quota      │  (own orgs)
                                                  │ G7 Usage & attribution  │
                                                  │ G8 Data-plane bypass    │
                                                  └ G11 Provider boundary   ┘
                                                              │
                                                              ▼
                                        G9 Faults (destructive, serial)
                                                              │
                                                              ▼
                                        G10 Model lifecycle (destructive, serial)
                                                              │
                                                              ▼
                                        Run teardown (undeploy M1/M2, inventory check)
```

| Group | Cases (P0) | Destructive | Parallel-safe | Today / INF-2 |
|---|---|---|---|---|
| G0 Preflight | GV-01, GV-02, CPA-UI-03 | No (read-only) | Yes | Today |
| G1 Run fixtures | CPA-GIT-03 | Creates shared models | No — runs once, first | Today (one spoke); full case INF-2 |
| G2 Smoke | T-UI-03 | No | — (gate) | Today |
| G3 Onboarding & sign-in | CPA-GIT-13, CPA-UI-11, CPA-GIT-11, CPA-UI-12, T-UI-01, TA-01 | Own orgs only | Yes | Today |
| G4 Entitlement & isolation | T-UI-02, T-UI-04, EN-01, EN-02, SEC-01, TA-02, TA-03 | No | Yes | Today (denial "nothing ran" needs Q1) |
| G5 Access changes | TA-04, TA-05, EN-03, EN-04 | Own orgs only | Yes (kit per test) | Today; cross-spoke parts INF-2 |
| G6 Routing & quota | RT-01, TL-01 | Own orgs only | Yes (kit per test) | INF-2 for the cross-spoke assertions |
| G7 Usage & attribution | UA-01, TA-07, T-UI-05, T-UI-06, TA-08 | No | Yes | Today; spoke split INF-2 |
| G8 Data-plane bypass | SEC-03 | No (creates a probe pod in a `qe-` namespace) | Yes | Today |
| G11 Provider boundary | CPA-UI-01 | No | Yes | Today, once `provider.identities` defines U-UNKNOWN |
| G9 Faults | RT-03, RS-01, RS-03, RS-05 (conditional) | **Yes** | **No — alone** | RT-03 today; others INF-2 |
| G10 Model lifecycle | RT-02, CPA-GIT-06 | **Yes** | **No — alone** | INF-2 |
| Excluded | CPA-UI-04, CPA-GIT-01, RS-02, FO-01 | — | — | See §4 |

All 41 P0 cases appear exactly once above.

### G0 — Preflight (gate)

Purpose: prove the environment is fit before anything is created (test plan GV-01 says
this explicitly). Read-only. If G0 is red, stop the run.

| Case | Jira | Persona | What the test checks |
|---|---|---|---|
| GV-01 | RHAI-19917 | U-CPA | ManagedClusters `JOINED`/`AVAILABLE`, GridSites Active, grid ready condition, `ai-grid-ready` policy compliant, one tenant hostname whose `/v1/models` answers (empty or existing list, not an error), each cluster runs only its role's software. |
| GV-02 | RHAI-17178 | U-CPA | Each spoke lists the others as peers; no enrollment service; no OpenShift AI on hub; inference gateway trusts the ingress identity. |
| CPA-UI-03 | RHAI-17269 | U-CPA | API: `ag list clusters` matches ACM exactly once each with role/region/health. UI: same in the provider console cluster view (smoke #2). |

Also records: component versions/digests, Argo revision, topology mapping, API-server
identity of each context, and the entry-gate checklist outcome. After G1 deploys the
models, G0's serving-evidence check (§2.2) sends one request and confirms the usage
record's `cluster_name` names the inference spoke; every routing assertion depends on it.

### G1 — Run fixtures

Deploys M1 and M2 (§2.3) and asserts **CPA-GIT-03** (RHAI-19924, U-CPA): each inference
spoke reports Ready, one InferenceProvider per spoke, aggregated status Ready, and
`/v1/models` lists M1 once. With one spoke today the "aggregates two spokes" assertion
is **blocked (topology)**; the rest runs. Must finish Ready before G2.

### G2 — Smoke (gate)

**T-UI-03** (RHAI-17180, U-T-A1), steps 1–5 of the top-use-case list: tenant user signs
in, sees M1, creates a key in the portal (secret shown once, key shows its subscription),
and gets a chat answer through the endpoint the portal shows. Usage recorded against
U-T-A1 is checked in G7, not here, so the gate stays fast. Kit: org A with U-T-A1 and
`SUB-Standard-A`. If G2 is red, stop the run.

### G3 — Onboarding and sign-in

The onboarding journey itself, end to end. Each test onboards fresh orgs.

| Case | Jira | Persona | Path | Notes |
|---|---|---|---|---|
| CPA-GIT-13 | RHAI-19925 | U-CPA | API | Scripted onboarding; TA-A's token carries the org with `admins` role in `maas/orgs`; users carry groups. |
| CPA-GIT-11 | RHAI-19921 | U-CPA | API | Subscription + `MaaSAuthPolicy` via catalog, delivered by Argo, both Ready; U-T-A1 creates a key and calls M1 within limit. |
| CPA-UI-11 | RHAI-19920 | U-CPA | UI | Onboard `qe-org-a` in the console; onboard again (record result, `OQ-10`); onboard org B and confirm org A unchanged. |
| CPA-UI-12 | RHAI-19922 | U-CPA | UI | Create subscription in the console; invalid input (limit 0, window `1d`) refused, nothing committed. `OQ-9`. |
| T-UI-01 | RHAI-19931 | U-T-A1 | UI | First sign-in with company login; right org/groups; no project selectors. Variant (users directly in Keycloak) only if supported. |
| TA-01 | RHAI-17179 | U-TA-A | UI + API | Admin signs in via org IdP, `/v1/me` shows admin, creates a working key for M1. |

### G4 — Entitlement and isolation

Read-mostly. One kit per suite: org A (`SUB-Standard-A`: M1, M2) and org B
(`SUB-Min-B`: M1 only), with U-T-A1, U-T-A3 (no group), U-TA-A, U-TA-B, U-T-B1, keys
K-A1 and K-B1. Limits set high enough that this suite never hits quota.

| Case | Jira | Persona | What the test checks |
|---|---|---|---|
| T-UI-02 | RHAI-19932 | U-T-A1, U-T-B1 | A sees M1, M2; B sees M1 only; M1 listed once. API + UI. |
| T-UI-04 | RHAI-17184 | U-T-A3 | No-group user: sign-in refused, or no models and key creation refused (record which, `OQ-5`); no inference succeeds. |
| EN-01 | RHAI-17183 | U-T-A1, U-T-B1 | A succeeds on M1, M2; B succeeds on M1, refused on M2, and M2 never ran for B. |
| EN-02 | RHAI-19937 | U-T-B1 | Refused-model response byte-identical to non-existent-model response (status, body, headers). |
| SEC-01 | RHAI-19943 | U-T-B1 | Forged identity headers: M2 refused 403 and not run; M1 succeeds but usage recorded only to B (usage read uses G7 helpers). |
| TA-02 | RHAI-17185 | U-TA-A, U-TA-B | A's admin cannot list/revoke B's members/keys by URL or API (403); K-B1 still works. |
| TA-03 | RHAI-19926 | U-T-A1, U-TA-A | User sees no admin navigation, admin APIs 403; tenant admin gets 403 from provider endpoints/console and cannot create a key for another user. |

"Refused **and** nothing ran on any spoke" needs serving evidence (Q1). Until Q1 is
answered, the refusal half runs and the "nothing ran" half is reported **blocked**.
With usage-log evidence (Q1), "nothing ran" is checked as: the refused request's record
carries a refusal status and no successful record from any inference cluster appears for
it. A missing record alone is not proof (usage capture can drop records), so the result
states which evidence was used.

### G5 — Access changes (kit per test)

These tests change subscriptions, group membership or keys and measure how long the
change takes. Each test builds its own kit so a change in one test cannot affect another.

| Case | Jira | Persona | What the test checks |
|---|---|---|---|
| TA-04 | RHAI-19928 | U-TA-A, U-T-A2 | Adding A2 to `qe-org-a-users` grants M1/M2 and a working key; moving A2 to `qe-org-a-tier2` switches to `SUB-Min-A`. Record time (`OQ-3`). |
| TA-05 | RHAI-19927 | U-TA-A | Removing A2 from the group removes access; K-A2 behaviour recorded (`OQ-4`); demoted admin's next admin call refused. Record times. |
| EN-03 | RHAI-19938 | U-CPA, U-T-A1 | Remove M2 / re-add / raise M1 limit / lower below usage; same key throughout; 429 after lowering. Record each time (`OQ-3`). Cross-spoke part INF-2. |
| EN-04 | RHAI-19939 | U-TA-A | Admin revokes K-A1 in the portal; refused within the key-check cache time (60 s default); K-A2 keeps working. |

Group membership changes use the approved Keycloak user patch (reference IdP).
Tenant-admin steps (revoke another user's key in EN-04, member/key views in TA-05) run
both ways: the API test uses the tenant-admin API, the UI test uses the portal. The
`ag` utilities currently manage only the caller's own keys, so the API variant needs a
tenant-admin API in the deployed build; if none exists, the API variant is a product
gap and the UI variant still runs.
Subscription changes use `ag patch subscription` through CPA.

### G6 — Routing and quota (kit per test)

| Case | Jira | Persona | What the test checks |
|---|---|---|---|
| RT-01 | RHAI-19935 | U-T-A1 | 50 requests each: M2 served only by its one spoke; M1 only by spokes that run it. Needs Q1 and INF-2. |
| TL-01 | RHAI-17170 | U-T-A1 | Exhaust 2000 tokens / 2 min, refused 429, recovers after window. "One budget across spokes, not per spoke" needs Q1 and INF-2. |

Today: TL-01's single-spoke exhaustion and reset can run and are reported separately from
the blocked cross-spoke assertion. RT-01 is blocked until INF-2 and Q1.

### G7 — Usage and attribution

One kit: org A (A1, A2, TA-A) and org B (B1, TA-B). The suite first sends a known number
of requests per user/model and records the token counts each response reports, then waits
for usage ingestion (bounded; see Q5), then runs the checks.

| Case | Jira | Persona | Path | What the test checks |
|---|---|---|---|---|
| UA-01 | RHAI-17191 | U-CPA | API (`ag get usage`) + UI | Each request once, right org/user/model/spoke, tokens match; provider console usage view agrees. Application dimension is `OQ-11`. Spoke-split variant INF-2; scale-to-zero variant in G9. |
| TA-07 | RHAI-19929 | U-TA-A | UI | Personal and org views; org view shows both users' requests/tokens. |
| T-UI-05 | RHAI-19933 | U-T-A1 | UI | Only own usage, summed across spokes (sum across spokes INF-2). |
| T-UI-06 | RHAI-19934 | U-T-A1 | UI + direct backend call | Colleague's usage: 403 or empty. |
| TA-08 | RHAI-19930 | U-TA-A | UI + direct calls | Org B usage via filter edit, datasource query, forged header, B's ID: 403 or no B data. |

The repository has no tenant-side usage utility; tenant usage checks drive the portal.
The direct-backend probes in T-UI-06/TA-08 are test-only helpers under `tests/`.

### G8 — Data-plane bypass

**SEC-03** (RHAI-19944, U-CPA, Partial): call the inference spoke's back gateway and model
service directly, once from outside the clusters and once from a pod in a `qe-` namespace on
the inference spoke, without grid certificates. Every call refused; no usage recorded. The
"untrusted peer" variant needs a second trust authority and is **not** planned (environment).

### G11 — Provider boundary

**CPA-UI-01** (RHAI-19919, U-CPA / U-UNKNOWN, Partial): U-UNKNOWN is refused in the console
UI, gets 403 from the backend API directly, and is refused by the Perses relay for a
non-allowlisted path. The person running the tests defines U-UNKNOWN (a hub user with no
provider permissions) and U-CPA in `provider.identities`; the suite reads which entry is
which from its own settings (default names `cpa-admin` and `unauthorized`). API variant:
`--provider-identity unauthorized` calls must get 403. UI variant: signing in as that user
is refused.

### G9 — Faults (destructive, serial, after all parallel groups)

Runs only when no other group is running. Acts only on the run's own models (M1/M2), with
`oc` against the inference spoke(s). Each test restores the model and verifies recovery in
teardown; a failed restore stops the run.

| Case | Jira | Fault | Today / INF-2 |
|---|---|---|---|
| RT-03 | RHAI-19936 | Scale M2 to zero on its only spoke: 3 requests get the same clean service-unavailable error naming nothing internal, no other spoke tries; scale up, 3 succeed with the same key. | Today ("no other spoke tried" needs Q1) |
| RS-01 | RHAI-17189 | Scale M1 to zero on one spoke (gateway left up): traffic moves to the other and returns; record requests sent to the stopped spoke and for how long (`OQ-12`). Gateway-stop and flapping variants included. | INF-2, Q1 |
| RS-03 | RHAI-17190 | Drain one spoke: no new requests, in-flight long requests complete, none dropped. | INF-2; **blocked on `OQ-7`** (how to drain) |
| RS-05 | RHAI-19946 | While one spoke is unavailable: B still refused M2, A1's budget continues without reset. | INF-2; **conditional on Q4** (the case says "cut off"; model scale-to-zero would be a substitute) |

UA-01's "scale-to-zero partway" variant also runs here, reusing G7's helpers.

### G10 — Model lifecycle (destructive, serial, last)

Uses a separate lifecycle model (same SmolLM2 settings) deployed and removed inside this
group, so shared M1/M2 are untouched until run teardown. Requires the second spoke.

| Case | Jira | What the test checks |
|---|---|---|
| RT-02 | RHAI-17186 | Model served by spoke X; add it on spoke Y, remove from X; same URL and key keep working, now served by Y. |
| CPA-GIT-06 | RHAI-17188 | Model on two spokes under steady traffic; remove from one; that spoke stops serving and its InferenceProvider is deleted; the other stays Ready; errors limited to in-flight requests or the cutover budget (`OQ-8`). Deviation: two spokes, not three. |

Capacity: a third model pod may not fit alongside M1/M2. If it stays Pending, G10 reports
**blocked (capacity)**; it must not undeploy M1/M2 to make room (see Q7).

### Run teardown

Undeploy M1/M2, compare the ownership inventory with what remains, and report anything
left behind. Cleanup never touches resources the run did not create, `saas`, `main` or other
protected realms.

## 4. Excluded P0 cases

| Case | Jira | Why excluded |
|---|---|---|
| CPA-UI-04 | RHAI-17177 | Adds a cluster to the Grid (environment change). |
| CPA-GIT-01 | RHAI-19923 | Stands up the Grid from labels/charts (environment provisioning). |
| RS-02 | RHAI-19941 | Cuts off a whole spoke (nodes stopped or network blocked). |
| FO-01 | RHAI-19942 | Needs three inference spokes, a changeable routing order and spokes made unreachable. Even with INF-2 only a partial run is possible; see Q4. |

These still need to be run by hand when the environment allows; they stay in Jira as planned.

## 5. How a run reports results

- Every test carries in its metadata: case ID, Jira key, persona(s), priority, automation
  class, `OQ-*` tags, and any deviation from §2.1.
- Outcomes are kept distinct: **passed**, **failed**, **blocked** (with reason: topology,
  capacity, Q-number, entry-gate item), **expected failure** (tracked product gap only),
  **skipped**. A case tagged with an open `OQ-*` records what happened but is never
  reported as passed.
- API and UI results for the same case are reported separately (pytest markers `api` / `ui`).
- Run examples (to be finalized with the first suite): `pytest -m "api and p0"`;
  `pytest -m ui` (headless); `pytest -m ui --headed --slowmo 500` to watch the journey.
- JUnit XML per group; failure artifacts (sanitized responses, Playwright traces) kept
  private. No API keys, passwords, JWTs or cookies in any report.
- Timings that the plan says to record (propagation, cache expiry, failover detection) are
  written to the results even when the test passes.

## 6. Build order for co-developers

1. Shared plumbing: run ID, ownership inventory, the tenant kit (§2.4), result metadata,
   a usage-record helper (wait for ingestion, filter by run org, read `cluster_name`), and
   a provider-console sign-in helper for `provider.identities` (OpenShift OAuth form; this
   belongs with the reusable login utilities, so it is a separate utility change).
   Validate by building and tearing down one kit.
2. G0 and G1 (gate + models), then G2 smoke. Nothing else starts until these are green on
   the current environment.
3. Parallel-safe groups, API first: G4 → G3 → G5 → G7 → G6 → G8. UI journeys follow their
   API counterparts.
4. G9 RT-03 (runs today). Remaining G9/G10 when the second spoke exists.
5. G11 once `provider.identities` is filled in for the target environment.

Suggested ownership split: plumbing + G0/G1/G2 (one person, first), then one owner per
group. Groups touch only their own orgs, so they can be developed independently once the
kit exists.

## 7. Open questions

Each question blocks only the listed work. Owners and answers to be filled in.

| # | Question | Blocks | Owner / answer |
|---|---|---|---|
| Q1 | **Answered 2026-11-10:** use usage-log `cluster_name`. Remaining check (G0): confirm it names the serving inference spoke, not the ingress log producer; and agree that "refusal record + no inference-cluster success record" is enough evidence that nothing ran. | RT-01, TL-01 cross-spoke, UA-01 spoke field, RS-01, all "nothing ran" checks | Owner: answered; verification pending |
| Q2 | **Answered 2026-11-10:** U-UNKNOWN is defined by the user in `provider.identities` (now supported by the configuration). | CPA-UI-01 | Answered |
| Q3 | When will the second inference spoke exist, what is its name, and which spoke is "kept running" (M2's home) versus disposable for faults? | G1 full, G6, G9 (except RT-03), G10 | |
| Q4 | For RS-05 and FO-01, is scaling the model to zero an acceptable substitute for "spoke cut off / unreachable", recorded as a deviation? Or should they stay excluded? | RS-05, FO-01 | |
| Q5 | What is the expected usage-ingestion delay (request → provider record → tenant view)? We need a polling ceiling; without it we can only record the delay. | G7 | |
| Q6 | What signal says a new subscription is live (Argo Synced/Healthy, `MaaSSubscription` Ready, or first successful call), and how long should a fixture wait? Typical end-to-end onboarding time decides whether per-test kits in G5/G6 are practical. | Tenant kit, G5, G6 | |
| Q7 | Can the inference spoke(s) fit three SmolLM2 pods at `2 CPU / 4Gi`? If not, may G10 reuse M2 instead of its own model (a deviation)? | G10 | |
| Q8 | **Answered 2026-11-10:** U-CPA's console sign-in comes from `provider.identities` (`username`, `password-env`, `login-idp`, `login-origin`). Remaining gap: the framework's browser login only handles Keycloak forms; a provider-console (OpenShift OAuth) sign-in helper is still needed before UI provider tests. | CPA-UI-03 UI, CPA-UI-01 UI, CPA-UI-11, CPA-UI-12, UA-01 UI | Config answered; login helper open |
| Q9 | Is the CPA backend safe for several suites committing subscriptions to the Git catalog at the same time, or must subscription writes be serialized across suites? | Parallel execution of G3–G8 | |
| Q10 | **Answered 2026-11-10:** test both ways (API test and browser test). Remaining: which tenant-admin APIs exist in the deployed build for listing members/keys and revoking another user's key; a missing one is reported as a product gap for the API variant. | TA-02, TA-05, EN-04 | Approach answered; API inventory open |
| Q11 | The DoD wants P0s run on a clean environment by someone who did not write them. Who runs the acceptance pass, and on which environment? | Release reporting, not development | |
| Q12 | **Answered 2026-11-10:** users come from the suite; each suite's setup creates them on its own realm. | Tenant kit | Answered |

Test-plan open questions that will be recorded rather than answered by these tests:
`OQ-3` (G5), `OQ-4` (TA-05), `OQ-5` (T-UI-04), `OQ-7` (RS-03), `OQ-8` (CPA-GIT-06),
`OQ-9` (CPA-UI-12), `OQ-10` (CPA-UI-11), `OQ-11` (UA-01), `OQ-12` (RS-01).

## 8. Known risks from recent environment notes

Dated observations, not assertions; G0 rechecks them.

- Tenant portal public certificate hostname mismatch and the RHAI-21554 header regression
  with a temporary workaround (notes 2026-11-06). UI scenarios may fail for environment
  reasons; classify carefully.
- Model ownership conflict between demo and catalog definitions (RHAI-21636, 2026-11-07).
  Use distinct `qe-<run>` model names to avoid it.
- Inference worker capacity was the cause of several Pending model pods (2026-11-06/07).
- Provider usage forwarding depended on a workaround (2026-11-07); a redeploy may undo it.

## 9. Smart-routing research to revisit

Owner-requested references, captured 2026-11-19 for deeper understanding and future E2E planning:

- [Smart-routing design — hexfusion/designs](https://github.com/hexfusion/designs/blob/main/ai-grid/smart-routing/README.md).
- [Companion slide deck — requested starting slide](https://docs.google.com/presentation/d/11247xwZbFANVuRw21nwUI5tKkxRgHeFUtXJVKu_ZIl8/edit?slide=id.h1bcdb9fe72410f2_3_0#slide=id.h1bcdb9fe72410f2_3_0).

Read both sources before extending routing coverage. Record the reviewed design commit,
distinguish proposals from deployed behavior, and identify routing decisions and the
evidence needed to verify serving-spoke selection, eligibility and failover. Reconcile
findings with the consolidated test plan and P0-to-Jira mapping; preserve existing case
IDs, scope exclusions and open acceptance questions. These links have been captured for
future study; their contents have not yet been reviewed and add no acceptance assertions.
