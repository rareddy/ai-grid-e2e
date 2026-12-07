---
command:
- get
- user
summary: Show a user in a company realm.
examples:
- ag get user bob --realm acme-corp
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: User
  metadata:
    name: bob
    realm: acme-corp
  spec:
    email: bob@acme.corp
    groups:
    - research
    passwordEnv: ACME_BOB_PASSWORD
    permanentPassword: true
manifest_options: []
---

- Runs as the Keycloak admin for the company realm (reference IdP only).
