---
command:
- remove
- organization
summary: Delete an organization.
examples:
- '# Preview (shows the UUID to confirm)'
- ag remove organization acme-corp --dry-run
- '# Delete'
- ag remove organization acme-corp --apply --confirm-organization ORGANIZATION_UUID
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Organization
  metadata:
    name: acme-corp
  spec:
    realm: acme-corp
    domains:
    - acme.corp
    clientSecretName: acme-corp-broker
manifest_options:
- --dry-run
---

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- Automated deletion needs the exact `--confirm-…` value shown in the preview; with `-i` you type it instead.
- Refuses while the organization has subscriptions.
- Keeps the realm, users, groups and broker Secret.
- Only organizations created by `ag` are removed unless you add `--allow-unmanaged`; protected ones never are.
