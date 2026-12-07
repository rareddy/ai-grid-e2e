---
command:
- remove
- user
summary: Delete a user from a company realm.
examples:
- '# Preview'
- ag remove user bob --realm acme-corp --dry-run
- '# Delete'
- ag remove user bob --realm acme-corp --apply --confirm-user acme-corp/bob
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
- Automated deletion needs the exact `--confirm-…` value shown in the preview; with `-i` you type it instead.
- Only users created by `ag` unless `--allow-unmanaged`. Admin and service accounts are protected.
- Does not revoke the user's API keys.
