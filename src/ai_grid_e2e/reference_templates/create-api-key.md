---
command:
- create
- api-key
summary: Create a key for one eligible subscription as the signed-in tenant user.
examples:
- ag create api-key qe-key --session company-admin -i
- ag create api-key qe-key --subscription qe-standard --secret-file .secrets/qe-key.key
  --apply
guides:
- api-keys.md
- tenant-authentication.md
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
- --secret-file
- .secrets/qe-key.key
---

Uses the selected tenant identity, never a provider administrator. Reuses a verified named browser session or signs in using configured credentials. Browser authentication requires the ui extra and installed browser; see the authentication guides. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. --subscription is the exact accessible subscription_id_header, not an assumed provider display name. The subscription determines models and token limits. The one-time secret is saved privately; --secret-file must be a new file. Keep the user/environment-scoped ownership receipt for revocation.
