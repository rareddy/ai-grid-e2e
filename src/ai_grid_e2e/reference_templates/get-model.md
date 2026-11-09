---
command:
- get
- model
summary: Read a model in the selected scope.
examples:
- ag get model opt-125m
guides:
- tenant-models.md
- provider-inventory.md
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
- --as
- tenant
- --session
- acme-alice
---

Tenant scope is the default; --as provider selects the provider catalog and its credentials. The selector chooses API/identity scope, not impersonation. Exact names must match uniquely; use an ID to disambiguate.
