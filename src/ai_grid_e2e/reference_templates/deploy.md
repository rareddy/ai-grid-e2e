---
command:
- deploy
summary: Deploy a model.
examples:
- ag deploy model acme-opt-125m -i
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

- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
