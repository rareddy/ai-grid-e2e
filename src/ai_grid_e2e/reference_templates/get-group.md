---
command:
- get
- group
summary: Read a group in the selected scope.
examples:
- ag get group research --realm qe-company
guides:
- groups.md
- command-identities.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Group
  metadata:
    name: research
    realm: qe-company
manifest_options: []
---

Uses Keycloak administration credentials. This existing user/group operation is a known deviation from the provider/tenant API boundary; see command identities.
