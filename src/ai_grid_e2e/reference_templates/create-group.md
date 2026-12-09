---
command:
- create
- group
summary: Create a group in a company realm.
examples:
- ag create group research --realm acme-corp --apply
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Group
  metadata:
    name: research
    realm: acme-corp
manifest_options:
- --dry-run
---

- Runs as the Keycloak admin for the company realm (reference IdP only).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- Add users to it with `ag create user --group` or `ag patch user`.
- Groups named `admins` and `users` also grant the `saas-broker` role of the same name; re-running adds a missing mapping.
