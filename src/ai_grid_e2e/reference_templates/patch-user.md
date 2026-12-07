---
command:
- patch
- user
summary: Enable or disable a user, or change their groups or roles.
examples:
- '# Disable a user'
- ag patch user bob --realm acme-corp -p '{"enabled":false}' --apply
- '# Replace group membership'
- ag patch user bob --realm acme-corp -p '{"groups":["research"]}'
- '# Make the user an organization admin'
- ag patch user bob --realm acme-corp -p '{"roles":["users","admins"]}'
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
- Fields: `enabled`, `groups` (replaces direct membership), `roles` (`users`/`admins`). Everything else is kept; `[]` removes all.
- Refuses if the user changed since the preview. Disabling does not revoke API keys.
