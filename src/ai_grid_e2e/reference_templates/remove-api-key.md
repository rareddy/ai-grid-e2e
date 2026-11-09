---
command:
- remove
- api-key
summary: Revoke a utility-owned API key belonging to the signed-in user.
examples:
- ag remove api-key qe-key --session company-admin --dry-run
guides:
- api-keys.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: APIKey
  metadata:
    name: qe-key
  spec:
    subscription: qe-standard
    expiresIn: 30d
manifest_options:
- --session
- company-admin
- --dry-run
---

Uses the selected tenant identity, never a provider administrator. Reuses a verified named browser session or signs in using configured credentials. Browser authentication requires the ui extra and installed browser; see the authentication guides. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Preview by name or ID; confirm the exact key ID with --confirm-api-key ID when applying. Requires this user's ownership receipt; there is no unmanaged override. Preserves the subscription.
