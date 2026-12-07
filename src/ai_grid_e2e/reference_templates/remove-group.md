---
command:
- remove
- group
summary: Delete an empty group from a company realm.
examples:
- '# Preview'
- ag remove group research --realm acme-corp --dry-run
- '# Delete'
- ag remove group research --realm acme-corp --apply --confirm-group acme-corp/research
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
- Automated deletion needs the exact `--confirm-…` value shown in the preview; with `-i` you type it instead.
- Refuses groups that still have members or subgroups.
