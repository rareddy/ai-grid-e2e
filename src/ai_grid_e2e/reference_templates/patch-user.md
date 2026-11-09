---
command:
- patch
- user
summary: Patch a user's enabled state, direct groups or organization broker roles.
examples:
- ag patch user bob --realm acme-corp -p '{"enabled":false}'
guides:
- resource-utilities.md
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
- --patch
- '{"enabled":false}'
---

Uses Keycloak administration credentials. Keycloak is the maintained reference customer IdP. User/group management is a permanent approved direct Keycloak exception; production customers bring their own IdP. See command identities. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. groups replaces direct membership with existing group paths; roles replaces only saas-broker users/admins assignments. Omitted fields and unrelated roles, email, password and attributes are preserved. Empty arrays remove those grants. No Keycloak atomic transaction/version guarantee exists; failure can leave a partial update. Disabling users or removing grants does not revoke issued API keys. Supply exactly one of --patch/-p or --patch-file. Shared deletion flags are not used for patches.

The preview captures directory state. Apply refuses changes since that preview,
then verifies the affected fields after writes. Python callers use
plan_user_patch/apply_user_patch in keycloak.users; see the automation guide.
