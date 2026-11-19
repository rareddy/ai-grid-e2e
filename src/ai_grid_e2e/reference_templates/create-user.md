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

Uses Keycloak administration credentials. Keycloak is the maintained reference customer IdP. User/group management is a permanent approved direct Keycloak exception; production customers bring their own IdP. See command identities. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Select existing AI Grid Tenant User groups using repeated --group or --no-groups. With groups selected, the organization role defaults to users; admins is explicit and separate from group membership. Supplied email addresses are verified by default. Repeating create also verifies an existing email and removes only VERIFY_EMAIL; passwords and unrelated required actions are preserved. --verify-test-email remains a compatibility flag and is not required. Passwords use an environment reference or masked interactive input (one * per character).

Native group/client-role provisioning uses only the company realm and can run
before Grid organization onboarding. It validates local broker mappers and role
scope without reading or changing shared saas settings. The result does not prove
Grid login or entitlement. --organization-alias is a legacy selector; native
provisioning ignores it with a warning. Historical organization-JSON transport
retains its linked-organization checks. See the
[provisioning boundary](../users.md#shared-realm-prerequisite).

New user passwords are always permanent (`temporary: false`); no first-login
password change is requested by this utility. `--permanent-password` is retained
for compatibility and is not required. Resource files may omit `permanentPassword`
or set it to `true`; `false` is rejected. Existing passwords and unrelated required
actions are preserved.
