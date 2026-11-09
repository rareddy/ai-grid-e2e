---
command:
- remove
- user
summary: Delete a user from a company realm.
examples:
- ag remove user bob --realm acme-corp --dry-run
guides:
- users.md
- command-identities.md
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
manifest_options:
- --dry-run
---

Uses Keycloak administration credentials. Keycloak is the maintained reference customer IdP. User/group management is a permanent approved direct Keycloak exception; production customers bring their own IdP. See command identities. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Requires ownership or explicit --allow-unmanaged and --confirm-user REALM/USERNAME for automated deletion. Protects administration/service accounts. This does not promise revocation of previously issued API keys.
