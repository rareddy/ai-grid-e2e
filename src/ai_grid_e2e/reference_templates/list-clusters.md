---
command:
- list
- clusters
summary: Read clusters in the selected scope.
examples:
- ag list clusters
guides:
- resource-utilities.md
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Cluster IDs are ManagedCluster identifiers, not local context names. Exact names must match uniquely; use an ID to disambiguate.
