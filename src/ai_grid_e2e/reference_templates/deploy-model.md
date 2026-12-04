---
command:
- deploy
- model
summary: Deploy a model through the provider API to eligible inference clusters.
examples:
- ag deploy model acme-opt-125m -i
- ag deploy model acme-opt-125m --uri hf://facebook/opt-125m --target-cluster inference-east
  --replicas 1 --dry-run
guides:
- models.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Model
  metadata:
    name: acme-opt-125m
  spec:
    uri: hf://facebook/opt-125m
    targetClusters:
    - inference-east
    replicas: 1
manifest_options:
- --dry-run
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Discover targets dynamically; repeat --target-cluster for multiple ManagedCluster names (not kubeconfig contexts). Supply serving presets, runtime/image and resources required by the hardware. The hub is protected. A successful catalog write is not evidence of serving readiness.

--base-ref takes an installed configuration name, such as
v3-6-0-kserve-config-llm-template-cpu. Container image references belong in --image;
they are rejected as preset names. Omitting both uses KServe's default NVIDIA vLLM image, so the command first reads each
target's ManagedCluster on the hub (read-only, through the provider hub context) and refuses
if any target has no allocatable nvidia.com/gpu, or if there is no hub context to check. Placement eligibility is checked again before preview/apply; a
rejection reports the provider's current eligible clusters.

Successful text output is model/NAME deployed after verified catalog readback
(-v adds the full result on stderr). Check progress with
ag get model NAME --as provider -o json, using the same provider settings. JSON
returns result: deployed, changed: true, status: saved, catalog_verified: true,
deployment_verified: false.
Cluster readiness and inference require separate validation; SavedToGit does not
mean the model is serving.

HTTP 5xx or transport failures during creation leave submission unconfirmed;
the model may have been saved. If Create succeeds but Get fails, the command
reports accepted creation with failed catalog verification. Check the catalog
before retrying. Writes are never automatically retried, and the original error
category and HTTP metadata remain available in the audit.
