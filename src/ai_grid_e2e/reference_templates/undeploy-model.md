---
command:
- undeploy
- model
summary: Remove a model deployment from the provider catalog.
examples:
- ag undeploy model acme-opt-125m --dry-run
- ag undeploy model acme-opt-125m --apply --confirm-model acme-opt-125m
guides:
- models.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Model
  metadata:
    name: acme-opt-125m
  spec:
    uri: hf://facebook/opt-125m
    targetClusters:
    - inference-east
    replicas: 1
manifest_options:
- --dry-run
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Requires exact model-name confirmation and utility ownership or explicit --allow-unmanaged. Referencing subscriptions block removal; the command preserves them. Catalog absence does not establish live cleanup. Typed deletion prompts require --interactive; otherwise provide the exact --confirm-* flag, even with a terminal attached.
