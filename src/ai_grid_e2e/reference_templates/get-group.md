---
command:
- get
- group
summary: Show a group in a company realm.
examples:
- ag get group research --realm acme-corp
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Group
  metadata:
    name: research
    realm: acme-corp
manifest_options: []
---

- Runs as the Keycloak admin for the company realm (reference IdP only).
