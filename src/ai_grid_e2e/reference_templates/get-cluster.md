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

The optional --type filter has the same semantics as ag list clusters: ingress and
inference each include combined clusters; combined selects combined clusters only.
A type mismatch returns an empty list. Omitting the filter preserves the full
exact-read behavior. A matching label does not prove readiness or Grid enablement.
