---
command:
- patch
summary: Update supported fields using a JSON merge patch.
examples:
- ag patch model acme-opt-125m -p '{"spec":{"replicas":2}}'
guides:
- resource-utilities.md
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

Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Only --type merge is supported: objects merge, arrays replace, and null deletes fields. Supply exactly one of --patch/-p or --patch-file. Provider writes use explicit field masks, optimistic version locks and readback; conflicts fail without retry. Readback does not establish serving convergence.
