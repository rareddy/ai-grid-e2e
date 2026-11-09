---
command:
- create
- user
summary: Create a user in an existing company realm.
examples:
- ag create user bob --realm qe-company -i
guides:
- users.md
- groups.md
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

Uses Keycloak administration credentials. This existing user/group operation is a known deviation from the provider/tenant API boundary; see command identities. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Select existing AI Grid Tenant User groups using repeated --group or --no-groups. With groups selected, the organization role defaults to users; admins is explicit and separate from group membership. Email must be verified for login; only controlled .test accounts may use --verify-test-email. Passwords use an environment reference or hidden interactive input.
