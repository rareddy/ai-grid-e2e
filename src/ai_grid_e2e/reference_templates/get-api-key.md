---
command:
- get
- api-key
summary: Show one of your API keys.
examples:
- ag get api-key alice-inference --session acme-alice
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
---

- Runs as the tenant user signed in with `ag login --session NAME`; it never signs in itself.
- Shows key metadata, never the secret.
