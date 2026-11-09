---
command:
- undeploy
- model
summary: Remove a model deployment from the provider catalog.
examples:
- ag undeploy model qe-model --dry-run
- ag undeploy model qe-model --apply --confirm-model qe-model
guides:
- models.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Model
  metadata:
    name: qe-model
  spec:
    uri: hf://facebook/opt-125m
    targetClusters:
    - qe-inference
    replicas: 1
manifest_options:
- --dry-run
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Requires exact model-name confirmation and utility ownership or explicit --allow-unmanaged. Referencing subscriptions block removal; the command preserves them. Catalog absence does not establish live cleanup.
