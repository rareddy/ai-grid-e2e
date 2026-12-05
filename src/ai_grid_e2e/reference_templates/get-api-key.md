---
command:
- get
- api-key
summary: Read a api-key in the selected scope.
examples:
- ag get api-key alice-inference
guides:
- resource-utilities.md
- api-keys.md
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

Uses the selected tenant identity, never a provider administrator. Reuses a session already signed in with ag login (or an --user-token-env end-user token); it never signs in itself, and a session that is not signed in is an error. Lists this user's selected key metadata only; neither secrets nor hashes are returned. Reading does not require a utility ownership receipt. Exact names must match uniquely; use an ID to disambiguate.
