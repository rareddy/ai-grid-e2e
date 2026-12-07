---
command:
- create
summary: Create a resource.
examples:
- '# Preview, then create'
- ag create realm acme-corp --dry-run
- ag create realm acme-corp --apply
- '# Create from a YAML file'
- ag create subscription -f subscription.yaml --apply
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
- Models are deployed with `ag deploy model`.
