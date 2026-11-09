---
command:
- patch
- cluster
summary: Patch a provider cluster using restricted JSON merge semantics.
examples:
- ag patch cluster inference-east -p '{"metadata":{"labels":{"ai-grid/enabled":"true"}}}'
guides:
- resource-utilities.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Cluster
  metadata:
    name: inference-east
manifest_options:
- --dry-run
- --patch
- '{"metadata":{"labels":{"ai-grid/enabled":"true"}}}'
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Supports permitted provider metadata labels/annotations, not infrastructure creation or deletion. Capacity changes require exact --confirm-cluster NAME alongside --apply. Updates that withdraw a deployed model placement are refused; unrelated models and subscriptions do not block ordinary label updates. Incomplete placement information blocks capacity withdrawal conservatively. Protects the hub and last available ingress; use designated disposable spokes or an agreed shared-service maintenance window. Supply exactly one of --patch/-p or --patch-file. Uses optimistic version locking and saved-field readback, not serving convergence checks. Preview omits values; review the patch file before applying.
