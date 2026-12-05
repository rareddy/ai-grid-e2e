# AI Grid E2E

Python project for AI Grid functional tests and complete UI scenarios, with reusable
administration utilities. Realm commands create/remove company directories. Separate
organization commands connect existing realms or OIDC IdPs to AI Grid.
User commands create/remove realm-local accounts and assign AI Grid Tenant User groups.
Group commands create/remove the company realm group definitions offered during user creation.

Browse the [ag command reference](docs/cli/README.md) for kubectl-style command pages,
examples and all options. Start with [ag create](docs/cli/ag-create.md),
[ag list](docs/cli/ag-list.md), or [ag query](docs/cli/ag-query.md) for inference.

See the [code architecture diagrams](docs/architecture.md) for the CLI, reusable
library, authentication paths and API boundaries.

Cloud provider admin and tenant admin are separate identities. The cloud provider
admin provisions realms, organizations, users/groups, subscriptions and model deployments. Both
identities can read models and subscriptions through different APIs: the provider
reads the platform catalog; the tenant reads its authorized scope. Model/subscription
reads default to the tenant path; `--as provider` selects provider inventory.
Tenant browser model reads use the same MaaS-only API as the web Model endpoints
page. See [tenant model discovery](docs/tenant-models.md) for session-worker upgrade
instructions.
The tenant admin uses company SSO to manage API keys. Each API key selects one eligible subscription.
See [all commands by identity and operation](docs/command-identities.md).

Additional utilities provide key/directory/cluster inventory,
API-key inference (including streaming), and `ag patch` for subscriptions, deployed
models, organizations, cluster membership/placement labels and user grants/state.
See [inventory, patches and inference](docs/resource-utilities.md) for commands,
supported fields, confirmation requirements and backend limitations.

Configure network proxies once through the shared
[network policy](docs/cli/configuration.md#explicit-proxy-configuration), including
HTTPX and browser-based tools. Python tests can call the same guarded
[organization and patch helpers](docs/automation.md#provider-lifecycle-and-patches-from-python)
as the CLI.

Follow the [end-to-end example](#end-to-end-example) to onboard a company, deploy a
model, grant a subscription, create a tenant API key, run inference and inspect usage.

```text
src/ai_grid_e2e/   Python support package
tests/unit/       Offline support-code checks
.config/          Local environments and credentials (gitignored)
.logs/            Private command audit logs (gitignored)
.state/           Private ownership and browser-session metadata (gitignored)
.secrets/         One-time tenant API-key files (gitignored)
examples/         Shareable configuration templates and usage examples
docs/             Project documentation
pyproject.toml    Packaging, dependencies, pytest markers, and check settings
uv.lock           Reproducible dependency resolution
```

Use Python 3.11+ and `uv`:

```bash
uv sync --frozen --extra dev --extra ui
uv run --frozen --extra dev --extra ui ruff check .
uv run --frozen --extra dev --extra ui ruff format --check .
uv run --frozen --extra dev --extra ui mypy
uv run --frozen --extra dev --extra ui python -m ai_grid_e2e.cli_reference --check
uv run --frozen --extra dev --extra ui pytest tests/unit --junitxml=reports/unit.xml
```

To measure coverage locally, add `--cov=ai_grid_e2e --cov-report=term-missing`
to the unit command. Tests have a 600-second infrastructure hang limit.
CI integration is deferred; tests must still support unattended, headless execution.

`ag` is the CLI name; `ai-grid` remains available as an alias. Run `uv sync --frozen
--extra dev` after updating this checkout to install the new command.

### Run `ag` without `uv run`

Install `ag` once as an editable uv tool. It lands in `~/.local/bin` (must be on
`PATH`), and source edits in this checkout take effect without reinstalling:

```bash
uv tool install --editable '.[ui]'
ag list clusters
```

Run `uv tool install --editable --reinstall '.[ui]'` after a dependency change in
`pyproject.toml`; `uv tool uninstall ai-grid-e2e` removes it. Inside a shell where
`source .venv/bin/activate` has run, `ag` from the project environment works too.

Configuration, audit logs and private state are relative to the current directory
(`.config/ai-grid.yaml`, `.logs/`, `.state/`), so run `ag` from this checkout's root.
Elsewhere, pass `--environment PATH` and set `AG_AUDIT_DIR` and `AG_STATE_DIR` to
absolute paths; otherwise the configured environment is not found.

### Tab completion

`ag` completes verbs, resources and options through
[argcomplete](https://kislyuk.github.io/argcomplete/). Register it once per shell
(add the line to `~/.bashrc` or `~/.zshrc`):

```bash
eval "$(uvx --from argcomplete register-python-argcomplete ag ai-grid)"
```

Checked in bash; argcomplete's script also registers itself for zsh, which has not
been tried here. Completion works for any `ag` on `PATH` (uv tool or an activated
`.venv`); `uv run ag` is not completed. Values such as model or organization names
are not completed, because looking them up needs credentials.

When changing commands, regenerate the reference with
`uv run --frozen --extra dev python -m ai_grid_e2e.cli_reference` and include the
updated pages. Run the freshness check locally before completing the change. See [reference maintenance](docs/cli-maintenance.md)
for updating descriptions, examples and task guides alongside script changes.

## Resource files

Use individual command flags or kubectl-style YAML/JSON resource documents:

```bash
ag create -f examples/resources/subscription.yaml --dry-run
ag deploy -f examples/resources/model.yaml --dry-run
ag get -f examples/resources/model.yaml --as provider -o json
ag patch model acme-opt-125m -p '{"spec":{"replicas":2}}' --dry-run
```

Every command except `ag query` prints human-readable tables or `KIND/NAME RESULT`
lines by default and accepts `-o json|yaml|name`; exit codes follow kubectl (0
success, 1 any error including not found and an invalid command line). See
[output and exit codes](docs/automation.md#output-and-exit-codes).

See [resource files](docs/resource-files.md) for kinds, fields, stdin examples and
cleanup. Shared configuration and execution confirmations stay outside the file.

Python tests can use the shared [environment loader and connection factories](docs/automation.md)
without constructing CLI arguments. Provider, Keycloak and tenant connections apply
the selected environment's configured resource protections within their context.
Set absolute `AG_STATE_DIR` and `AG_SECRETS_DIR` when automation changes working
directories; explicit output/state flags take precedence.

## End-to-end example

Keycloak is the maintained reference customer IdP for this walkthrough. Production
customers bring their own IdP; see [the identity model](docs/command-identities.md#customer-idp-and-keycloak-reference-implementation)
and [external IdP onboarding](docs/organizations.md#create).

This example uses a fresh company realm/organization `acme-corp`, group
`ai-grid-users`, tenant administrator `alice`, model `acme-smollm2`, subscription
`acme-standard` and key `alice-inference`. Use a fresh company/model prefix for each
run and replace it consistently. These are example names, not resources assumed to
exist in your environment.

Run the commands in order. **CPA** steps use provider/platform credentials;
**TA** steps use the new company user's SSO identity. Realm, group and user setup
uses Keycloak administrator credentials; the existing group/user utilities are
[documented API-boundary exceptions](docs/command-identities.md#api-boundary-audit).

### 1. Prepare the environment

Set up [shared configuration](docs/cli/configuration.md) with the target Grid's
cluster contexts, `provider` connection, `keycloak.url`, and `tenant.url` and
`tenant.login-origin`. Configure trusted certificates and prepare the
[headless Chrome prerequisites](docs/headless-authentication.md). Common connection
and TLS options are documented on that shared page.

Install browser support for tenant login:

```bash
uv sync --frozen --extra dev --extra ui
```

Log in to the cluster contexts named in `.config/ai-grid.yaml` beforehand (for
example `oc login`); `ag` uses only those contexts and never logs in itself. The
provider context must identify the CPA host; Keycloak discovery searches the
clusters in the selected Grid context. If several Keycloak deployments are found,
use its shared placement options to select the intended one.

### 2. Create the company realm and group — Keycloak administrator

Commands: [create realm](docs/cli/ag-create-realm.md),
[create group](docs/cli/ag-create-group.md).

```bash
uv run ag create realm acme-corp --apply   # also creates groups admins and users
uv run ag create group ai-grid-users --realm acme-corp --apply
```

Realm creation creates the directory groups `admins` and `users` by default
(`--group` replaces them, `--no-groups` skips them); this walkthrough adds
`ai-grid-users` as its entitlement group, to select later for both the user and the
subscription. Its name alone does not grant the organization administrator role.

### 3. Create the organization — CPA

The realm command prepared `saas-broker`, its `users`/`admins` roles and native
claim mappers, and wrote the client secret to the CPA hub as the broker Secret
`acme-corp-broker` (namespace `ai-grid-idp-secrets`, key `client-secret`). It also
saved the organization IdP config `.config/idp/acme-corp.json`, which references
that Secret; its result reports both. Re-running step 2 also prepares a realm
created by the older realm-only utility. Compatible clients and Secrets are reused
without secret rotation. See [CPA broker Secret](docs/create-realm.md#cpa-broker-secret).

The company callback uses the same realm/organization alias:
`<keycloak-url>/realms/saas/broker/acme-corp/endpoint`. The following CPA command
creates the shared organization/IdP connection separately.

Commands: [create organization](docs/cli/ag-create-organization.md),
[get organization](docs/cli/ag-get-organization.md).

```bash
uv run ag create organization acme-corp \
  --idp-config-file .config/idp/acme-corp.json --domain acme.corp --apply
uv run ag get organization acme-corp -o json
```

The IdP file carries the company issuer. CPA creates the organization and its
shared login connection. Record the returned organization UUID for usage filtering.
Continue when this connection is ready; the user/group and subscription checks
need its broker configuration.

### 4. Create the company tenant administrator — Keycloak administrator

Command: [create user](docs/cli/ag-create-user.md).

Company user provisioning uses only the reference company IdP and can also run
before organization onboarding. It does not require changes or access to the
shared `saas` realm. See [the provisioning boundary](docs/users.md#shared-realm-prerequisite).

Collect a password in Bash without putting its value in command history. Keep the
same shell for user creation and tenant login; in Jenkins, bind this variable from
a credential instead.

```bash
read -r -s -p 'Password for alice: ' ACME_ALICE_PASSWORD
printf '\n'
export ACME_ALICE_PASSWORD

uv run ag create user alice --realm acme-corp \
  --email alice@acme.corp --first-name Alice --last-name Morgan \
  --group ai-grid-users --role admins \
  --password-env ACME_ALICE_PASSWORD --apply
```

`--role admins` grants the AI Grid organization administrator role; `--group`
controls subscription membership. The utility marks `alice@acme.corp` verified in
the company realm by default. It preserves existing passwords and unrelated
required actions. Shared-realm verification, if required by the platform's IdP
trust configuration, remains separate; this command does not modify `saas`.

### 5. Deploy the model — CPA

Commands: [list clusters](docs/cli/ag-list-clusters.md),
[deploy model](docs/cli/ag-deploy-model.md),
[get model](docs/cli/ag-get-model.md).

```bash
uv run ag list clusters --type inference
uv run ag deploy model acme-smollm2 \
  --uri hf://HuggingFaceTB/SmolLM2-135M-Instruct --interactive
uv run ag get model acme-smollm2 --as provider -o json
```

The deployment command offers eligible inference clusters dynamically. Select the
intended target and an installed serving preset compatible with its hardware,
review the preview and approve it. A small model still needs a compatible serving
runtime; the default NVIDIA configuration does not imply CPU support. See
[deployment options](docs/models.md) for unattended placement/preset flags and a
copyable pinned vLLM CPU image example. Pass container images with `--image`;
the serving-preset prompt accepts installed configuration names only.

Wait for serving reconciliation/readiness in the provider console before inference.
The provider catalog read confirms the saved definition; it does not establish
that inference is ready.
Successful submission prints `model/NAME deployed`; JSON output reports
`result: deployed`, `status: saved`, `catalog_verified: true` and
`deployment_verified: false`.
If submission returns HTTP 503 or a transport error, check the catalog using the
same provider settings before retrying; the write outcome may be unknown.

### 6. Grant the model through a subscription — CPA

Commands: [create subscription](docs/cli/ag-create-subscription.md),
[get subscription](docs/cli/ag-get-subscription.md).

```bash
uv run ag create subscription acme-standard --organization acme-corp \
  --group ai-grid-users --model acme-smollm2 \
  --token-limit 10000 --window 1m --apply
uv run ag get subscription acme-standard --as provider -o json
```

The subscription grants this organization's `ai-grid-users` group access to the
model with a 10,000-token/minute limit. Allow the saved subscription/access policy
to reconcile before tenant checks. Creation reads organization/model information
and writes through CPA. Group names are supplied directly and must match token
groups. To select or validate groups from the reference Keycloak IdP, add
`--groups-from-keycloak`; only that option requires separate read-only directory
credentials. See [subscription prerequisites](docs/subscriptions.md).

### 7. Sign in as the new tenant administrator — TA

Add this entry under the selected environment's `tenant.identities` mapping; use
the gateway and trusted Keycloak origin already set in shared configuration:

```yaml
acme-alice:
  username: alice@acme.corp
  password-env: ACME_ALICE_PASSWORD
  login-idp: acme-corp
```

Commands: [login](docs/cli/ag-login.md),
[list models](docs/cli/ag-list-models.md),
[list subscriptions](docs/cli/ag-list-subscriptions.md).

```bash
uv run --extra ui ag login --session acme-alice --insecure
uv run --extra ui ag list models --as tenant --session acme-alice --insecure
uv run --extra ui ag list subscriptions --as tenant --session acme-alice --insecure
```

These development-environment examples use `--insecure` to disable certificate
verification. Keep that option consistent when reusing the browser session; omit
it throughout when the gateway and Keycloak certificates are trusted.

These commands authenticate as Alice using headless Chrome and reuse her verified
session. Confirm that `acme-smollm2` is visible and ready and the intended
subscription is administered by Alice. If access has not appeared, check
reconciliation and the organization/group/role mapping before proceeding.

To sign in yourself through the website, close any existing session and run:

```bash
uv run ag logout --session acme-alice
uv run --extra ui ag login --session acme-alice -i --insecure
```

Answer **y** to **Use these login settings?**, then press Enter at the
sign-in method prompt to accept **browser**. Type **password** for automatic login.
The utility detects
successful login and reuses that browser session for the following tenant commands.

### 8. Create a key for the subscription — TA

Commands: [create api-key](docs/cli/ag-create-api-key.md),
[list api-keys](docs/cli/ag-list-api-keys.md).

```bash
uv run --extra ui ag create api-key alice-inference --session acme-alice \
  --expires-in 1h --secret-file .secrets/alice-inference.key --interactive --insecure
uv run --extra ui ag list api-keys --session acme-alice --insecure
```

Choose the accessible subscription corresponding to `acme-standard` from the
list, review the preview and approve creation. The picker uses the tenant API's
exact `subscription_id_header`; do not assume it equals the provider display name.
For unattended creation, replace `--interactive` with
`--subscription EXACT_TENANT_SUBSCRIPTION_ID --apply`.

The key inherits that subscription's model access and limits. Its secret is saved
once in `.secrets/alice-inference.key` with private permissions; it is not printed and
existing files are preserved by default. Add `--overwrite-secret-file` to replace a
private output file when minting a new key; see [secret output](docs/api-keys.md).

### 9. Run inference — tenant API-key identity

Command: [query](docs/cli/ag-query.md).

Save the request and call the configured tenant gateway:

```bash
mkdir -p .state
cat > .state/acme-chat.json <<'JSON'
{
  "messages": [{"role": "user", "content": "Say hello in one sentence."}],
  "max_tokens": 32
}
JSON

uv run ag query acme-smollm2 \
  --api-key-file .secrets/alice-inference.key --request-file .state/acme-chat.json --insecure
```

Check for a successful OpenAI chat response. Add `--stream` to receive streaming
JSON events. Inference uses only the API key and configured gateway, without a
browser, SSO login or `--extra ui`. Each invocation sends a real request and consumes
quota; failed requests are not automatically retried.
For HTTP 429, the CLI explains the rate limit and shows a numeric `Retry-After`
delay when provided. It identifies token limits only when the server explicitly
reports a recognized token-limit code or message; a generic 429 cannot distinguish
token limits from other rate limits or capacity restrictions.

### 10. Inspect recorded usage — CPA

Command: [get usage](docs/cli/ag-get-usage.md).

```bash
uv run ag get usage --since 15m --model acme-smollm2 -o json
uv run ag get usage --since 15m --model acme-smollm2 --limit 20 -o json
```

The first command summarizes request and token counts; the second returns up to
20 individual usage records. Add `--organization-id ORGANIZATION_UUID` using the UUID recorded
in step 3 to restrict attribution to this company. Check the organization/model,
response type and recorded token counts. Collection can lag the request; an empty
result is not evidence that no request ran. Both commands use CPA monitoring APIs,
independently of Alice's session. See [usage interpretation](docs/usage.md).

### Finish and cleanup

Close Alice's local browser with [logout](docs/cli/ag-logout.md):

```bash
uv run ag logout --session acme-alice
unset ACME_ALICE_PASSWORD
```

Logout leaves the API key active. When finished with the resources, revoke it with
[remove api-key](docs/cli/ag-remove-api-key.md) as its owner before removing the
[subscription](docs/cli/ag-remove-subscription.md) and
[model deployment](docs/cli/ag-undeploy-model.md) as CPA. Remove the
[user](docs/cli/ag-remove-user.md) and [group](docs/cli/ag-remove-group.md), then the
[organization](docs/cli/ag-remove-organization.md) and
[realm](docs/cli/ag-remove-realm.md). Organization removal checks for subscriptions
and preserves the company realm, users and groups; directory membership is managed
separately in the IdP. Realm removal deletes its broker client, the unchanged tracked local
secret export and the owned CPA broker Secret after dependency checks and confirmed
realm deletion. Remove the organization connection that uses the Secret first.
Deletion commands preview by default and require apply plus exact-target confirmation.

## Audit and further utilities

Every CLI invocation appends sanitized events to private `.logs/ag-YYYY-MM-DD.log`
(UTC). Set `AG_SESSION_ID` before the walkthrough to group its commands into one
session. Logs include targets, outcomes and replay references, with credentials and
request/response bodies excluded. See [command audit](docs/audit.md).

For updates and other inventory operations, see [patch](docs/cli/ag-patch.md),
[resource utilities](docs/resource-utilities.md) and the
[complete command reference](docs/cli/README.md). Common configuration stays in
[its shared page](docs/cli/configuration.md).

Functional and scenario test subfolders will be created when their cases are implemented.
See [AGENTS.md](AGENTS.md) for the test plan and research, and
[tests/README.md](tests/README.md) for test instructions. CI integration is deferred.
This walkthrough is a live procedure; offline utility tests do not execute it.
