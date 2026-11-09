---
command:
- create
summary: Create a resource.
examples:
- ag create realm acme-corp -i
- ag create organization acme-corp --dry-run
guides: []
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

Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Models use ag deploy model.
