---
command:
- undeploy
summary: Undeploy a workload through the cloud provider admin API.
examples:
- ag undeploy model qe-model --dry-run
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

Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation.
