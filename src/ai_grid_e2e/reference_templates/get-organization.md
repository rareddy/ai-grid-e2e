---
command:
- get
- organization
summary: Read an organization in the selected scope.
examples:
- ag get organization acme-corp
guides:
- organizations.md
- provider-inventory.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Organization
  metadata:
    name: acme-corp
  spec:
    realm: acme-corp
    domains:
    - acme.corp
    clientSecretName: acme-corp-broker
manifest_options: []
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Exact names must match uniquely; use an ID to disambiguate.
