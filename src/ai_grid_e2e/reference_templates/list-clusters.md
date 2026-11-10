---
command:
- list
- clusters
summary: Read clusters in the selected scope.
examples:
- ag list clusters
- ag list clusters --type ingress
- ag list clusters --type inference -o json
- ag list clusters --type combined
guides:
- resource-utilities.md
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Cluster IDs are ManagedCluster identifiers, not local context names. Exact names must match uniquely; use an ID to disambiguate.

--type filters the provider inventory by its ai-grid/role label. ingress includes
ingress and combined clusters; inference includes inference and combined clusters;
combined selects combined clusters only. Omit --type for the full inventory, including
clusters without a Grid role. Filtering does not establish Grid enablement,
readiness or model-placement eligibility. Empty matches return an empty list.
