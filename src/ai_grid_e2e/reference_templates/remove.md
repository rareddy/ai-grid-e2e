---
command:
- remove
summary: Delete a resource.
examples:
- '# See what would be deleted'
- ag remove realm acme-corp --dry-run
- '# Delete it'
- ag remove realm acme-corp --apply --confirm-realm acme-corp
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

- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- Automated deletion needs the exact `--confirm-…` value shown in the preview; with `-i` you type it instead.
- A missing target is an error; add `--ignore-not-found` to treat it as success.
- Models are removed with `ag undeploy model`.
