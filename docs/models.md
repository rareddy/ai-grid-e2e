# Deploy a model

`ag deploy model` saves a model through the provider API and its GitOps catalog.
It deploys an LLMInferenceService on each selected inference cluster and publishes
an ExternalModel/MaaSModelRef through ingress. Organizations and groups are not
inputs to deployment; subscriptions grant tenant access separately.

Start interactively:

```bash
uv run ag deploy model --context ai-grid-hub --interactive
```

The CLI asks for the deployment name and artifact URI. It fetches eligible inference
clusters with `Models/ListPlacementClusters`, displays a plain list, and asks yes/no
for each. Multiple selections are supported; nothing is selected by default. These
are ACM ManagedCluster names, which may differ from local kubeconfig contexts.
It also asks for an installed serving preset name when neither presets nor an image
were supplied. A preset is an installed configuration name, not a container image;
use `--image` for an image reference. Blank uses the platform's default NVIDIA vLLM
image, which the GPU check below refuses on clusters without GPUs. It then previews the deployment and asks
whether to apply it. `--dry-run` suppresses the apply question; `--apply` authorizes
saving without that question. Interactive mode requires a terminal.

For an unattended preview, specify the inputs:

```bash
uv run ag deploy model acme-opt-125m \
  --context ai-grid-hub --uri hf://facebook/opt-125m \
  --target-cluster inference-a --target-cluster inference-b \
  --base-ref YOUR_INSTALLED_PRESET \
  --request cpu=2 --request memory=8Gi --limit memory=8Gi \
  --replicas 1 --dry-run
```

Replace the target names and preset with values from your deployment. Add `--apply`
instead of `--dry-run` to save. `--replicas` defaults to one **per target cluster**;
one deployment ID remains the served model name across all targets. Static counts
0–99 are supported. Autoscaling is outside this utility's current scope.

Repeat `--base-ref`, `--request`, and `--limit` as needed. `--runtime` names an
installed serving runtime; `--image` overrides the serving container image.
Presets and runtime images are supplied explicitly, without a built-in catalog.
They must exist and be compatible with every selected target. Without a preset or
image, KServe uses its default NVIDIA vLLM configuration; a small model does not
imply CPU compatibility. In that case the command reads each target's ManagedCluster
on the hub, read-only through the provider's hub context, and refuses the deployment
if any target reports no allocatable `nvidia.com/gpu` (for example a CPU-only cluster)
or if no hub context is available to check. Pass `--base-ref` with a CPU preset
installed on the target, or `--image`. The check is the command's; `ag patch model`
does not repeat it. Requests/limits accept common nonnegative Kubernetes
quantities such as `2`, `500m`, and `8Gi`. Requests cannot exceed limits. Extended
resources require integral quantities and equal requests/limits; a request such as
`--request nvidia.com/gpu=1` supplies the matching limit automatically. The provider
and cluster admission perform remaining validation. The router enables the scheduler
and managed route, using the product's default gateway.

For the current CPU inference cluster, this previews a deployment with the same
pinned vLLM CPU image used by the existing SmolLM model:

```bash
uv run ag deploy model acme-smollm2 \
  --uri hf://HuggingFaceTB/SmolLM2-135M-Instruct \
  --target-cluster inf-spoke \
  --image registry.redhat.io/rhaii/vllm-cpu-rhel9@sha256:0ec0f5ff9a5ff263f58db0cfb19e3d7eef24b94c2d8629fe5145f5a8747e28c9 \
  --request cpu=2 --request memory=4Gi --dry-run
```

Replace `--dry-run` with `--interactive` to review and confirm creation. This image
and target were checked on the development environment; verify compatibility on
other deployments. CPA eligibility is checked again during planning and before
saving. If a target is rejected, the error includes the current eligible list;
the utility does not bypass the provider's placement checks.

Artifact schemes are `hf://`, `oci://`, `s3://`, `pvc://`, `http://`, and `https://`.
Embedded credentials, query strings and fragments are rejected. Configure artifact
access using the deployment's existing secret/preset mechanisms; this command does
not provision download credentials or accept secret environment values.

See [shared configuration](cli/configuration.md) for environment YAML, connection
options, credential references, TLS and interactive defaults.

`--target-cluster` selects model placement. The shared hosting options select the
provider console, which may run on a different cluster.

## Verification and ownership

Preview performs read-only placement and existence checks. Existing models are
refused, even if settings match; this command does not update, adopt, or overwrite them.
Apply repeats those checks, creates the model with an `ag-owner: ag-model:<unique-id>`
annotation, and verifies requested fields and ownership using `Models/Get`.
A failure after creation may leave the saved deployment in place; inspect the catalog
before retrying. There is no automatic rollback or mutation retry.

`status: saved` means catalog readback succeeded. Argo CD reconciliation, pod readiness,
ingress readiness, subscription access, and inference must be validated separately.
Successful output says the deployment was submitted.
JSON output includes `catalog_verified: true` and `deployment_verified: false`.
Check catalog progress with:

```bash
uv run ag get model acme-smollm2 --as provider -o json
```

Use the same provider configuration/overrides as the deployment command. A returned
`SavedToGit` state means the definition was saved; it does not confirm serving readiness.
HTTP 5xx, transport failures, and invalid responses during creation leave submission
unconfirmed. A successful Create followed by a failed Get is reported as accepted
creation with failed catalog verification. Inspect before retrying in either case;
the utility preserves the original error category and HTTP metadata and never
automatically resubmits a write.

Command/API metadata and resolved replay commands are recorded in the private
[command audit](audit.md), outside configuration under `.logs/`.

Offline tests support deployment prerequisites for `CPA-GIT-03` (U-CPA, P0, Auto),
[RHAI-19924](https://redhat.atlassian.net/browse/RHAI-19924). They do not establish
that case passed, nor `CPA-UI-09` (U-CPA, P1, Partial, OQ-9): this utility calls the API,
not the UI. The API contract was checked against backend revision
`064ebd3699e6fff1613670ba4000ff2a343d5bdc`; verify version compatibility on another Grid.

## Undeploy a model

Preview removal of the demo model:

```bash
uv run ag undeploy model acme-opt-125m --context ai-grid-hub
```

To preview and then confirm by typing its exact name:

```bash
uv run ag undeploy model acme-opt-125m --context ai-grid-hub --interactive
```

For Jenkins or other unattended execution:

```bash
uv run ag undeploy model acme-opt-125m --context ai-grid-hub \
  --apply --confirm-model acme-opt-125m
```

Undeploy removes the entire catalog model, including all placement indexes, through
`Models/Delete`. GitOps then reconciles deletion of the model's inference deployment
and publishing resources. It is not a way to remove just one placement, and does not
delete clusters or subscriptions. The provider blocks removal while a subscription
references the model. Review and remove those subscriptions separately if appropriate;
this command never cascades through tenant access or credentials.

A valid `ag-model:<unique-id>` ownership marker is required by default. For a model
created outside this utility, `--allow-unmanaged` deliberately permits removing that
exact reviewed model. It still requires exact-name confirmation, a valid catalog
version, and the provider's dependency checks. It does not bypass those protections.

`--apply` requires confirmation: use `--interactive` to type the exact name, or
provide `--confirm-model NAME`. A terminal alone never enables prompts. `--dry-run` performs no deletion and
never asks for confirmation. The deployment name is the only model input required;
URI, serving settings, and healthy eligible inference targets are unnecessary.
A missing catalog model is an error (`model "NAME" not found`, exit 1); add
`--ignore-not-found` to treat it as success (result `not-found`).

The CLI locks deletion to the previewed catalog version, refuses concurrent edits,
and does not retry failed mutations. It verifies absence using `Models/Get` and reports
`model/NAME undeployed` (JSON `status`: `catalog-entry-absent`). This does **not** establish live workload removal, traffic
withdrawal, or complete cleanup. Check Argo CD reconciliation and the affected clusters
separately. Audit replay deliberately omits the destructive confirmation so replay
requires fresh consent. Offline tests cover these guards; they do not execute the
provider UI model-retirement case `CPA-UI-10` or prove live decommissioning.

The model Create/Delete requests were also compared with backend revision
`6ce678741f6d8f55a6335ae916524e8118b9ed71`, pinned by cluster-gitops main
`f366884`; the request contract is compatible. Provider bearer authentication remains
separate from tenant SSO. See [security compatibility](security-contract-update.md).
