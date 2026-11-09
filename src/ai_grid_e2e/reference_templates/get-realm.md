---
command:
- get
- realm
summary: Read a realm in the selected scope.
examples:
- ag get realm qe-company
guides:
- create-realm.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Realm
  metadata:
    name: qe-company
manifest_options: []
---

Uses direct Keycloak administration, the approved realm utility exception.
