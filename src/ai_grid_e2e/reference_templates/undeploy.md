---
command:
- undeploy
summary: Undeploy a workload through the cloud provider admin API.
examples:
- ag undeploy model acme-opt-125m --dry-run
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

Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation.
