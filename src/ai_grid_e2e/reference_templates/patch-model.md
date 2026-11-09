---
command:
- patch
- model
summary: Patch a provider model using restricted JSON merge semantics.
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

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Supports model artifact, replicas, presets, runtime, router, serving container, scaling, placement and rollout fields. Placement requires an explicit nonempty name In selector of dynamically eligible inference clusters. Patch replicas and scaling separately. Protects the hub. Supply exactly one of --patch/-p or --patch-file. Uses optimistic version locking and saved-field readback, not serving convergence checks. Preview omits values; review the patch file before applying.
