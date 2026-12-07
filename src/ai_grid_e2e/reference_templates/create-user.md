---
command:
- create
- user
summary: Create a user in an existing company realm.
examples:
- '# Prompt for groups and a masked password'
- ag create user bob --realm acme-corp -i
- '# Unattended, password from a variable'
- ag create user bob --realm acme-corp --email bob@acme.corp --group users --password-env ACME_BOB_PASSWORD --apply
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

- Runs as the Keycloak admin for the company realm (reference IdP only).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- Pick existing groups with `--group` (repeat) or `--no-groups`. The organization role defaults to `users`; ask for `admins` explicitly.
- Passwords come from `--password-env` or masked input, and are permanent. Email is marked verified.
- Re-running repairs an unverified email and keeps the existing password.
