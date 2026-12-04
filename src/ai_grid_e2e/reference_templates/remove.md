---
command:
- remove
summary: Remove a resource after ownership, protection and dependency checks.
examples:
- ag remove realm acme-corp --dry-run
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

Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Deletion requires exact-target confirmation. Preview the target first; use the resource's --confirm-* option for automation. --allow-unmanaged, where supported, overrides ownership only. A missing target fails with exit 1 (NotFound), even for a preview; --ignore-not-found makes it a successful no-op with result not-found. Models use ag undeploy model.
