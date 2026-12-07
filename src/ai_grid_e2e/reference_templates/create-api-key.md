---
command:
- create
- api-key
summary: Create an API key for one of your subscriptions.
examples:
- '# Choose the subscription interactively'
- ag create api-key alice-inference --session acme-alice -i
- '# Unattended'
- ag create api-key alice-inference --session acme-alice --subscription acme-standard --secret-file .secrets/alice-inference.key --apply
- '# Replace an existing key file'
- ag create api-key alice-inference --session acme-alice --subscription acme-standard --secret-file .secrets/alice-inference.key --overwrite-secret-file --apply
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
- --secret-file
- .secrets/alice-inference.key
---

- Runs as the tenant user signed in with `ag login --session NAME`; it never signs in itself.
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- The key is written once to `--secret-file` (mode 0600); it is never shown again. Use it with `ag query --api-key-file`.
- `--subscription` is the subscription ID; with `-i` you pick from your eligible ones.
- The file must be new unless you add `--overwrite-secret-file` (that does not revoke the old key).
- A local receipt records the key so `ag remove api-key` can revoke it later.
