# Jenkins execution

`ag get usage` uses the configured provider identity and console API without browser
dependencies. Bind provider credentials and trust as for provider inventory, and
restrict saved usage results to private artifacts. See [usage queries](../docs/usage.md).

The root Jenkinsfile installs dev/UI dependencies, runs lint, format, type and CLI-reference
checks, then runs offline utility tests and publishes JUnit results from `reports/`.
The unit stage measures package coverage and publishes `reports/coverage/coverage.xml`
without a minimum-coverage gate. Tests have a 600-second infrastructure timeout;
this is a hang safeguard, not a product acceptance threshold. Live smoke closes its
fresh browser contexts in fixture teardown; it does not log out unrelated managed
sessions.
Optional tenant API/UI smoke stages are disabled by default; see [tenant smoke](#tenant-smoke).
Provide an agent labelled `ai-grid-e2e` with Python 3.11+ and `uv`; repository checkout and
dependency installation need access to the configured package index. The pipeline uses
the committed `uv.lock` and fails when checks fail.

The offline command-reference check runs
`uv run --frozen --extra dev python -m ai_grid_e2e.cli_reference --check`.
Regenerate and include command pages whenever scripts change; see
[reference maintenance](../docs/cli-maintenance.md).

Provisioning jobs additionally need `oc`, network access to the selected clusters/Keycloak,
an environment YAML configuration, and Jenkins credential bindings for a kubeconfig and
Keycloak service account. Tenant smoke uses only its tenant identity and gateway;
provider/Keycloak administrator credentials are not smoke prerequisites.
Provisioning jobs that create subscriptions also need a separate limited Keycloak
reader credential; administrator/bootstrap fallback is disabled for that read path.
Bind secrets through environment/file credentials. Use a unique DNS-safe run ID such as
`build-123` and resource names beginning
with `qe-build-123-`. Restrict provisioning privileges to designated test namespaces and
realm operations. Separate jobs/windows are needed for disruptive/shared-service tests.

The realm utility can discover placement from a local `--environment` YAML file with
cluster-admin credentials bound through environment variables, or use authenticated
kubeconfig contexts. Direct `--url` plus Keycloak credentials is also supported. Preview
is the default; an explicitly configured provisioning stage must pass `--apply` to write.
CLI cleanup also requires `--confirm-realm NAME` matching the target realm for an
unattended removal; `--apply` alone cannot delete resources in a Jenkins job.
See [realm utility](../docs/create-realm.md) for CLI options. The default pipeline makes
no live changes.

`ag create user` accepts an initial user password via `AI_GRID_USER_PASSWORD` or a
custom `--password-env` reference. Bind this separately from the Keycloak administrator
credential. `ag remove user` requires `--apply --confirm-user REALM/USERNAME` in a
non-terminal job. See [user utility](../docs/users.md).
User provisioning marks the supplied email as administrator-trusted/verified without
sending a verification message. `ag create group` defines the realm groups offered by
user creation; `ag remove group` requires `--apply --confirm-group REALM/GROUP` for CI
and refuses groups with members or subgroups. See [group utility](../docs/groups.md).

Subscription provisioning accepts `--organization NAME`, repeated `--group NAME` and
`--model ID`, and explicit `--token-limit N --window DURATION` (or `--unlimited`).
Use the hosting context token or bind an OpenShift console token to
`AI_GRID_PROVIDER_TOKEN`; Keycloak administrator credentials remain separate.
Organization name/UUID resolution uses CPA. Keycloak read access is required only
for the approved subscription group-discovery exception on creation; removal needs
CPA access only. Organization creation/removal likewise uses CPA exclusively; bind
its existing OIDC client Secret reference, not a Keycloak administrator credential.
See [organization prerequisites](../docs/organizations.md). Keep private creation
receipts under `.state/organizations/` available for later cleanup.
Removal additionally requires `--confirm-subscription ORGANIZATION_ALIAS/NAME` and
catalog ownership/version checks. Both writes go through the provider API/GitOps path;
add separate checks for live readiness/cleanup. See [subscription utility](../docs/subscriptions.md).

Live `ag` invocations write private command audit logs to `.logs/` by default. Set
`AG_SESSION_ID` to the Jenkins build/run ID and optionally `AG_AUDIT_DIR` to a restricted
workspace path. Keep any retained audit artifacts access-restricted; do not publish them
as public build output. See [command audit](../docs/audit.md).

For browser stages, install the `ui` extra and matching Playwright browser/system
dependencies in the agent image. MCP servers and interactive browser plugins assist
development; Jenkins does not need them.
See [headless login prerequisites](../docs/headless-authentication.md) for manual agent
and account setup. Install Google Chrome and the Python `ui` extra. Bind each domain
user's password to a protected environment variable and configure `tenant.login-origin`.
Run `ag login --session BUILD_USER --username EMAIL --password-env PASSWORD_VARIABLE`,
then reuse the session for model/API-key commands. No desktop,
Chrome plugin, MCP server or manually copied user token is required.
Use a dedicated per-job `AG_BROWSER_SESSION_DIR`; close that job's sessions with
`ag logout --all` only inside its isolated environment/gateway/state scope. Login
checks use `--ephemeral` with credential options rather than a cached session. The
Jenkinsfile runs offline checks by default; Chrome installation, user provisioning and credential
binding remain agent/job prerequisites. The optional live stages use fresh browser
contexts directly and close them during fixture teardown; they do not create managed
`ag login` workers.


Model provisioning uses `ag deploy model NAME --uri URI --target-cluster NAME` with
repeated target flags for multiple inference clusters. Pass the provider hosting
`--context` or configure `provider.context` in the environment file. Bind the host's
kubeconfig or `AI_GRID_PROVIDER_TOKEN`; Keycloak credentials are unnecessary. Supply
serving presets/images and resource quantities explicitly for the target hardware.
Preview is the default; add `--apply` only in an authorized provisioning stage.
Catalog readback does not verify model readiness. See [model deployment](../docs/models.md).

Model cleanup uses `ag undeploy model NAME --apply --confirm-model NAME` with the
same provider host configuration. Only utility-owned models are removable by default.
The provider rejects referenced models; remove reviewed test-owned subscriptions first.
Cleanup verifies catalog absence, not live resource disappearance. Replayed commands
omit `--confirm-model` and therefore need renewed confirmation.

Realm/user provisioning detects the flat or legacy OIDC contract. For current main,
company users carry plain groups/roles; IdP importers bind organization ID/name in
the shared realm. Preview records the detected contract. Updating startup imports
with `--override false` does not migrate an existing legacy realm. Prepare/migrate
the platform identity configuration separately; see [security compatibility](../docs/security-contract-update.md).

## Tenant smoke

Follow [the smoke run guide](../docs/tenant-smoke.md) to prepare the ordinary tenant
user, model, subscription and configuration. Enable **RUN_TENANT_SMOKE** and supply:

| Jenkins parameter | Credential type | Contents |
| --- | --- | --- |
| `GRID_ENVIRONMENT_CREDENTIAL` | Secret file | Common Grid YAML, with `tenant.identities.qe-smoke-user.password-env: QE_SMOKE_PASSWORD` and trusted gateway/login origin |
| `SMOKE_INPUTS_CREDENTIAL` | Secret file | Scenario YAML with `environment: ai-grid.yaml`, named identity, verified subject, model, subscription and environment notes |
| `SMOKE_PASSWORD_CREDENTIAL` | Secret text | That ordinary tenant user's password; exposed only as `QE_SMOKE_PASSWORD` |

Use a dedicated restricted workspace and install Google Chrome in the agent image.
If shared config selects Chromium instead, preinstall its pinned Playwright binary
and OS dependencies. Trust the gateway/Keycloak certificates in the agent and browser.
If configuration references a private CA file, provision it at the corresponding
path relative to the copied `.config/ai-grid.yaml`.

The pipeline copies the two configuration files into private `.config/` files,
runs the API test, then runs the UI test only if earlier stages succeeded. Each test
gets a fresh browser context and its own `qe-smoke-TIMESTAMP-NONCE` key. Teardown
revokes owned keys and removes their local secrets after confirmed readback.
Never reuse this setup for uncontrolled customer accounts.

Only JUnit and coverage XML are published by the pipeline. Do not archive `.config/`, `.secrets/`,
`.state/`, browser profiles or raw browser artifacts. Private run receipts and audit
remain in the restricted workspace for cleanup recovery; handle retention/access
through the job's policy. An aborted/killed agent may leave a one-day key; inspect
the run receipt and reconcile cleanup before discarding its ownership inventory.

Static checks include the UI support module but do not launch browsers. Missing live
configuration/readiness produces a nonzero setup error, while ordinary runs without
`--run-live` skip the live cases. Neither a skipped case nor an offline framework
test establishes a successful live smoke. Serving-spoke attribution and usage remain
outside this smoke subset.
