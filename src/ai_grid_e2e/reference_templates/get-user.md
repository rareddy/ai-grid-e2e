---
command:
- get
- user
summary: Read a user in the selected scope.
examples:
- ag get user bob --realm qe-company
guides:
- users.md
- command-identities.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: User
  metadata:
    name: bob
    realm: qe-company
  spec:
    email: bob@company.test
    groups:
    - research
    passwordEnv: QE_BOB_PASSWORD
    permanentPassword: true
    verifyTestEmail: true
manifest_options: []
---

Uses Keycloak administration credentials. This existing user/group operation is a known deviation from the provider/tenant API boundary; see command identities.
