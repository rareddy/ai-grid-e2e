---
command:
- remove
- api-key
summary: Revoke one of your API keys.
examples:
- '# Preview (shows the key ID)'
- ag remove api-key alice-inference --session acme-alice --dry-run
- '# Revoke'
- ag remove api-key alice-inference --session acme-alice --apply --confirm-api-key KEY_ID
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: APIKey
  metadata:
    name: alice-inference
  spec:
    subscription: acme-standard
    expiresIn: 30d
manifest_options:
- --session
- acme-alice
- --dry-run
---

- Runs as the tenant user signed in with `ag login --session NAME`; it never signs in itself.
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- Revokes only keys this tool created for the same user (no `--allow-unmanaged`).
- Keeps the subscription.
