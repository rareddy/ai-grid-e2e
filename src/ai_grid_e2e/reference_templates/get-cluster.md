---
command:
- get
- cluster
summary: Show a Grid cluster.
examples:
- ag get cluster inference-east
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Cluster
  metadata:
    name: inference-east
manifest_options: []
---

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
- Cluster IDs are ManagedCluster names, not kube contexts.
