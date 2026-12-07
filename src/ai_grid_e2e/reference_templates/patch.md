---
command:
- patch
summary: Change a resource with a JSON merge patch.
examples:
- '# Scale a model to 2 replicas (preview)'
- ag patch model acme-opt-125m -p '{"spec":{"replicas":2}}'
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

- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- JSON merge patch: objects merge, arrays replace, `null` deletes. Give `-p` or `--patch-file`, not both.
- Fails on a concurrent change (version lock) and verifies the saved fields; it does not wait for serving.
