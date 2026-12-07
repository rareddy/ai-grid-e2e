---
command:
- get
- realm
summary: Show a company realm.
examples:
- ag get realm acme-corp
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Realm
  metadata:
    name: acme-corp
manifest_options: []
---

- Runs as the Keycloak admin for the company realm (reference IdP only).
