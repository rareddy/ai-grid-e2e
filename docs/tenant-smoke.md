# Tenant smoke: setup, run and validate

Run the functional/API smoke first, then the UI smoke. Each signs in as the ordinary
tenant user **U-T-A1**, discovers M1, creates a key for an eligible subscription,
sends one real non-streaming inference request and revokes its own key in teardown.

| Test | Coverage |
| --- | --- |
| [`tests/functional/tenant/test_smoke.py`](../tests/functional/tenant/test_smoke.py) | Existing tenant authentication, model/subscription clients, `mint`, `chat` and `revoke`. Model discovery/key creation use APIs. |
| [`tests/scenarios/tenant/test_smoke.py`](../tests/scenarios/tenant/test_smoke.py) | **T-UI-03, smoke steps 1–5**, [RHAI-17180](https://redhat.atlassian.net/browse/RHAI-17180), P0/Auto/U-T-A1. Real portal login, visible ready model, UI-created key with subscription and one-time secret, then HTTP inference using the portal's displayed endpoint. |

These are independent tests with different keys and fresh browser contexts. A pass
requires a usable chat response and confirmed key-revocation readback. Generated
wording is not judged. Usage attribution and proof of the serving spoke are outside
this smoke subset; a smoke pass does not complete the full T-UI-03 case.

## 1. Prepare the deployed Grid

Use the [existing onboarding walkthrough](../README.md#end-to-end-example) and
[current Keycloak guide](../../ai-grid-work-notes/reference/keycloak-company-realm-admin-ui.md)
to prepare a test-owned company, group and ordinary tenant user. Prepare M1 and its
subscription with the provider utilities. The user must belong to the subscription's
owner group. Provision these prerequisites separately from the smoke.

- Use an **ordinary tenant user**, not CPA/cluster-admin or a tenant administrator.
  The README provisioning example creates an administrator; prepare U-T-A1 with the
  ordinary `users` role for this smoke. Keep any administrative setup credentials
  separate from this user's password.
- The account must be enabled with verified email, a permanent password, and no
  pending account-linking, profile, consent or other required actions. The shared
  automatic login supports the configured Keycloak forms. Google/MFA/CAPTCHA need
  another authentication adapter before unattended smoke is supported.
- M1 must be advertised as ready, provide OpenAI chat completions and be entitled
  through the selected subscription. Allow at least one day of key lifetime and
  enough quota for **two requests** (one per test, at most 32 generated tokens each,
  plus prompt tokens). No inference request is retried.
- Record deployed component images/revisions and topology as required by the
  [plan's environment gate](../../ai-grid-work-notes/reference/ai-grid-test-plan.md#3-environment-and-fixtures).
  The plan prepares M1 on two inference spokes. Record any smaller topology as a
  deviation; these smoke tests do not verify placement, Grid membership or versions.
  Keep the version/topology evidence with the run and summarize deviations in `notes`.
- Both gateway and Keycloak must have valid certificates trusted by the execution
  host and browser. These tests do not offer an insecure TLS bypass.

## 2. Install the runtime

From the repository root, with Python 3.11+ and `uv` installed:

```bash
uv sync --frozen --extra dev --extra ui
google-chrome --version
```

Install Google Chrome and its OS dependencies if that command is unavailable.
The default is headless Chrome. For Playwright Chromium instead:

```bash
uv run --frozen --extra dev --extra ui python -m playwright install --with-deps chromium
```

Then set `tenant.browser: chromium` in the shared environment. OS-library installation
may require your system administrator. No MCP server, browser plugin, personal browser
profile or manually copied token is needed. See [headless setup](headless-authentication.md)
for browser CA trust and account preparation. Installing a Python CA file alone does
not add it to Chrome's trust store.

## 3. Configure connections and the tenant identity

Reuse `.config/ai-grid.yaml`; create it from
[`examples/environment.example.yaml`](../examples/environment.example.yaml) if needed.
Under the selected context's existing `tenant` section, configure:

```yaml
tenant:
  url: https://maas.apps.example.com
  login-origin: https://keycloak.apps.example.com
  browser: chrome
  # certificate-authority: tenant-ca.pem  # Relative to ai-grid.yaml
  identities:
    acme-bob:
      username: bob@acme.corp
      password-env: ACME_BOB_PASSWORD
      login-idp: acme-corp  # The shared realm's company broker alias
```

Replace the example URLs and identity with your deployed values. This section belongs
inside the kubeconfig-style Grid context, not at the YAML root. Connection, trust and
credential references remain in the [shared configuration](cli/configuration.md).

In Bash, collect the user's password without putting its value in shell history:

```bash
read -r -s -p 'Smoke tenant password: ' ACME_BOB_PASSWORD
printf '\n'
export ACME_BOB_PASSWORD
uv run --frozen --extra ui ag login --session acme-bob -o json
```

Verify the account is U-T-A1. Record the returned **subject** for the next step.
This login is a setup check; each test will perform a fresh login itself.

## 4. Configure scenario inputs

```bash
umask 077
mkdir -p .config
cp -n examples/tenant-smoke.example.yaml .config/tenant-smoke.yaml
```

Edit `.config/tenant-smoke.yaml`:

```yaml
environment: ai-grid.yaml
environment-context: local
identity: acme-bob
expected-subject: REPLACE_WITH_VERIFIED_TENANT_SUBJECT
model: acme-smollm2
subscription: acme-standard
# Optional when the portal's displayed name differs from the model ID:
# model-search-name: SmolLM2
notes: "Record deployed revisions and topology deviations for this run."
```

The environment path is relative to this scenario file. Use the real public model ID
and exact tenant-visible `subscription_id_header`, obtainable with the existing
utilities:

```bash
uv run --frozen --extra ui ag list models --session acme-bob -o json
uv run --frozen --extra ui ag list subscriptions --session acme-bob -o json
```

The UI Name filter searches the displayed model name; set `model-search-name` if it
differs from `model`. The identity name selects existing configured credentials;
the smoke does not borrow its cached session. Scenario inputs reject literal
password/token fields. `.config/`, `.state/`, `.secrets/` and `.logs/` are gitignored.

## 5. Collect and preflight

Collection performs no network operations:

```bash
uv run --frozen --extra dev --extra ui pytest tests/functional/tenant tests/scenarios/tenant --collect-only -q
```

Read-only preflight signs in and verifies the subject, ready model, eligible
subscription, safe advertised endpoint and key-expiration configuration:

```bash
uv run --frozen --extra dev --extra ui pytest tests/functional/tenant/test_smoke.py --run-live --setup-only --tb=short
```

`--setup-only` exercises fixture setup/teardown without creating a key or calling
inference. It is a prerequisite check, not a successful execution of the test body.
Missing configuration, credentials, readiness or entitlement produces a nonzero
setup error. Configuration/read-only preflight errors include **BLOCKED prerequisite**;
login errors identify the failed sign-in step.

## 6. Run API, then UI

```bash
uv run --frozen --extra dev --extra ui pytest tests/functional/tenant/test_smoke.py --run-live --tb=short --junitxml=reports/tenant-api-smoke.xml
uv run --frozen --extra dev --extra ui pytest tests/scenarios/tenant/test_smoke.py --run-live --tb=short --junitxml=reports/tenant-ui-smoke.xml
```

Run the UI command after the API smoke passes. To enforce that order and stop on
the first failure in one invocation:

```bash
uv run --frozen --extra dev --extra ui pytest tests/functional/tenant/test_smoke.py tests/scenarios/tenant/test_smoke.py --run-live --maxfail=1 --tb=short --junitxml=reports/tenant-smoke.xml
```

Use `--smoke-config PATH` to select another environment/user/model/subscription input
file. The UI test also accepts `--headed` for local inspection. Do not enable traces,
screenshots, video or `--showlocals`; the suite rejects these because login and
one-time API-key values could be captured. Ordinary `pytest` runs skip live tests
unless `--run-live` is supplied.

## 7. Validate the result and cleanup

- Expect `1 passed` from each live command and no teardown errors. Collection,
  preflight, offline unit tests and skipped live tests are not acceptance passes.
- JUnit reports contain case/Jira/persona/coverage/run metadata. API and UI outcomes
  are distinct. A failed key cleanup produces a teardown error and nonzero exit.
- `.logs/ag-YYYY-MM-DD.log` records sanitized steps, API outcomes and allowlisted
  inference response headers (including a request ID when returned). Use the run ID
  in JUnit to find the matching entries; request/response bodies are excluded.
- `.state/test-runs/RUN_ID/run.json` records the run's gateway, subject, key metadata,
  inventory path and cleanup status. After success, expect `status: revoked` and no
  `.secrets/test-runs/RUN_ID/api-key` file. Subscription/user/model/organization remain.
- Revocation readback does not prove immediate inference denial; the gateway's
  authorization cache may lag. Revoked key metadata may remain in the portal.

If cleanup fails, retain the private receipt and inventory, inspect the key as the
same tenant identity and use the existing removal utility with the recorded values:

```bash
uv run --frozen --extra ui ag remove api-key KEY_ID --session acme-bob --state-dir .state/test-runs/RUN_ID/api-keys --apply --confirm-api-key KEY_ID
```

This recovery command works when the ownership inventory contains that key. An
uncertain create without sufficient ownership evidence is left for inspection; the
framework does not adopt/delete an unrelated key. Tests issue one-day keys to bound
exposure if interrupted by process termination or agent loss. Such interruptions
cannot guarantee Python teardown runs.

Close the optional setup session and clear the local password when finished:

```bash
uv run --frozen --extra ui ag logout --session acme-bob
unset ACME_BOB_PASSWORD
```

Keep private state, audit and failure evidence access-restricted. The UI selectors
were checked against dashboard `806ff64d711b15b3f8066464bb3e05f82aca7050`; inspect the
deployed portal if its contract differs. Offline framework checks are in
[`tests/unit/test_smoke_support.py`](../tests/unit/test_smoke_support.py).

## Jenkins

The [root Jenkinsfile](../Jenkinsfile) has an optional **RUN_TENANT_SMOKE** parameter.
Prepare Chrome/Chromium and trusted CAs in the agent image, and configure the three
credential IDs described in [CI setup](../ci/README.md#tenant-smoke).
The live stages run API before UI and publish JUnit results. The default pipeline
still runs only static checks and offline tests.

Cleanup failures retain the first sanitized exception type and, for HTTP errors,
status/product codes in the private recovery receipt. Error messages, credentials
and response bodies are excluded.
