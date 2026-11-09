---
command:
- remove
- user
summary: Delete a user from a company realm.
examples:
- ag remove user bob --realm qe-company --dry-run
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
manifest_options:
- --dry-run
---

Uses Keycloak administration credentials. This existing user/group operation is a known deviation from the provider/tenant API boundary; see command identities. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Requires ownership or explicit --allow-unmanaged and --confirm-user REALM/USERNAME for automated deletion. Protects administration/service accounts. This does not promise revocation of previously issued API keys.
