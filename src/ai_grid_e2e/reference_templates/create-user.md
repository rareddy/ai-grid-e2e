---
command:
- create
- user
summary: Create a user in an existing company realm.
examples:
- ag create user bob --realm acme-corp -i
guides:
- users.md
- groups.md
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

Uses Keycloak administration credentials. Keycloak is the maintained reference customer IdP. User/group management is a permanent approved direct Keycloak exception; production customers bring their own IdP. See command identities. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Select existing AI Grid Tenant User groups using repeated --group or --no-groups. With groups selected, the organization role defaults to users; admins is explicit and separate from group membership. Email must be verified for login; only controlled .test accounts may use --verify-test-email. Passwords use an environment reference or hidden interactive input.
