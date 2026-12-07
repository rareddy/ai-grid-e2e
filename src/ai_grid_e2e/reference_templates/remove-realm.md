---
command:
- remove
- realm
summary: Delete a company realm.
examples:
- '# Preview'
- ag remove realm acme-corp --dry-run
- '# Delete'
- ag remove realm acme-corp --apply --confirm-realm acme-corp
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Realm
  metadata:
    name: acme-corp
manifest_options:
- --dry-run
---

- Runs as the Keycloak admin for the company realm (reference IdP only).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- Automated deletion needs the exact `--confirm-…` value shown in the preview; with `-i` you type it instead.
- Refuses while an organization still uses the realm; remove the organization first.
- Only realms created by `ag` are removed unless you add `--allow-unmanaged`. `saas`, `main` and protected realms are never removed.
- Also removes the hub Secret and `idp/REALM.json` if unchanged since creation.
