---
command:
- patch
- user
summary: Enable or disable a user, or change their groups (and so their roles).
examples:
- '# Disable a user'
- ag patch user bob --realm acme-corp -p '{"enabled":false}' --apply
- '# Replace group membership'
- ag patch user bob --realm acme-corp -p '{"groups":["research"]}'
- '# Make the user an organization admin'
- ag patch user bob --realm acme-corp -p '{"groups":["users","admins"]}'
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

- Runs as the Keycloak admin for the company realm (reference IdP only).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- Fields: `enabled` and `groups` (replaces direct membership; `[]` removes all). Everything else is kept.
- Groups decide the role: `admins` grants the `admins` role, `users` the `users` role. A `groups` patch also removes any `admins`/`users` role assigned to the user directly, so only groups grant them.
- Refuses if the user changed since the preview. Disabling does not revoke API keys.
