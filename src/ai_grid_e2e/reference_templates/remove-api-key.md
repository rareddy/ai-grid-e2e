---
command:
- remove
- api-key
summary: Revoke a utility-owned API key belonging to the signed-in user.
examples:
- ag remove api-key alice-inference --session acme-alice --dry-run
guides:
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
- --dry-run
---

Uses the selected tenant identity, never a provider administrator. Reuses a session already signed in with ag login (or an --user-token-env end-user token); it never signs in itself, and a session that is not signed in is an error. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Preview by name or ID; confirm the exact key ID with --confirm-api-key ID when applying. Requires this user's ownership receipt; there is no unmanaged override. Preserves the subscription.

The receipt must match ID, name and subscription, plus username when readback has
recorded it. A recovery receipt saved before readback may omit username.
