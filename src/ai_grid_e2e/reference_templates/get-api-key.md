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

Uses the selected tenant identity, never a provider administrator. Reuses a verified named browser session or signs in using configured credentials. Browser authentication requires the ui extra and installed browser; see the authentication guides. Lists this user's selected key metadata only; neither secrets nor hashes are returned. Reading does not require a utility ownership receipt. Exact names must match uniquely; use an ID to disambiguate.
