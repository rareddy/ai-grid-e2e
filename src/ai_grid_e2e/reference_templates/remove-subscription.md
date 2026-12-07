---
command:
- remove
- subscription
summary: Delete a subscription.
examples:
- '# Preview'
- ag remove subscription acme-standard --organization acme-corp --dry-run
- '# Delete'
- ag remove subscription acme-standard --organization acme-corp --apply --confirm-subscription acme-corp/acme-standard
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Subscription
  metadata:
    name: acme-standard
    organization: acme-corp
  spec:
    groups:
    - research
    models:
    - opt-125m
    tokenLimit: 1000
    window: 1m
manifest_options:
- --dry-run
---

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- Automated deletion needs the exact `--confirm-…` value shown in the preview; with `-i` you type it instead.
- NAME is the ID or the requested name.
- Keys tied to it stop working but are not deleted.
- Only subscriptions created by `ag` unless `--allow-unmanaged`.
