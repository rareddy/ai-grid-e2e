---
command:
- patch
- cluster
summary: Change a cluster's Grid labels or annotations.
examples:
- '# Label a cluster'
- ag patch cluster inference-east -p '{"metadata":{"labels":{"ai-grid/enabled":"true"}}}'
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

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- JSON merge patch: objects merge, arrays replace, `null` deletes. Give `-p` or `--patch-file`, not both.
- Fails on a concurrent change (version lock) and verifies the saved fields; it does not wait for serving.
- Labels and annotations only. Capacity changes also need `--confirm-cluster NAME`.
- Refuses changes that would strand a deployed model; the hub and last ingress are protected.
