---
command:
- undeploy
- model
summary: Remove a deployed model.
examples:
- '# Preview'
- ag undeploy model acme-opt-125m --dry-run
- '# Remove'
- ag undeploy model acme-opt-125m --apply --confirm-model acme-opt-125m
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

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- Automated deletion needs the exact `--confirm-…` value shown in the preview; with `-i` you type it instead.
- Refuses while a subscription references the model.
- Only models created by `ag` unless `--allow-unmanaged`.
