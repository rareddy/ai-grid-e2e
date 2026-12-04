---
command:
- create
- api-key
summary: Create a key for one eligible subscription as the signed-in tenant user.
examples:
- ag create api-key alice-inference --session acme-alice -i
- ag create api-key alice-inference --subscription acme-standard --secret-file .secrets/alice-inference.key
  --apply
- ag create api-key alice-inference --session acme-alice --subscription acme-standard
  --secret-file .secrets/alice-inference.key --overwrite-secret-file --apply
guides:
- api-keys.md
- tenant-authentication.md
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

Uses the selected tenant identity, never a provider administrator. Reuses a verified named browser session or signs in using configured credentials. Browser authentication requires the ui extra and installed browser; see the authentication guides. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. --subscription is the exact accessible subscription_id_header, not an assumed provider display name. With -i and no --subscription, a single accessible subscription is selected automatically; otherwise each is offered as yes/no. The subscription determines models and token limits. The one-time secret is saved privately; --secret-file must be a new file unless --overwrite-secret-file is supplied. Keep the user/environment-scoped ownership receipt for revocation.

`--overwrite-secret-file` permits atomic replacement of your existing private
regular file, including the default output path. Creation failures preserve the old
file; replacement failures retain the new secret in a private `.pending` file named
in the error. Symlinks, directories and public files are refused. The option does
not rotate an existing active owned key, recover its secret or revoke the prior
file's remote key. Without the option, existing output stops minting.
