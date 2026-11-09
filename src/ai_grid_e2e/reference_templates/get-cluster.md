---
command:
- get
- cluster
summary: Read a cluster in the selected scope.
examples:
- ag get cluster inference-east
guides:
- resource-utilities.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Cluster
  metadata:
    name: inference-east
manifest_options: []
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Cluster IDs are ManagedCluster identifiers, not local context names. Exact names must match uniquely; use an ID to disambiguate.
