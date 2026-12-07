---
command:
- deploy
- model
summary: Deploy a model to inference clusters.
examples:
- '# Prompt for the model and target clusters'
- ag deploy model acme-opt-125m -i
- '# CPU preset on one inference cluster'
- ag deploy model acme-opt-125m --uri hf://facebook/opt-125m --target-cluster inference-east --base-ref v3-6-0-kserve-config-llm-template-cpu --replicas 1 --apply
- '# Check progress'
- ag get model acme-opt-125m --as provider -o json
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

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- `--target-cluster` takes cluster IDs from `ag list clusters --type inference` (repeat for several).
- Without `--base-ref` or `--image` it uses the NVIDIA vLLM image and refuses targets without GPUs.
- `model/NAME deployed` means saved to the catalog, not serving yet. Check with `ag get model NAME --as provider`.
- Failed writes are not retried; check the catalog before trying again.
