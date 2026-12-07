---
command:
- patch
- model
summary: Change a deployed model (replicas, placement, serving settings).
examples:
- '# Scale to 2 replicas'
- ag patch model acme-opt-125m -p '{"spec":{"replicas":2}}' --apply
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
- --patch
- '{"spec":{"replicas":2}}'
---

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- JSON merge patch: objects merge, arrays replace, `null` deletes. Give `-p` or `--patch-file`, not both.
- Fails on a concurrent change (version lock) and verifies the saved fields; it does not wait for serving.
- Patch replicas and autoscaling separately. Placement must name eligible inference clusters.
