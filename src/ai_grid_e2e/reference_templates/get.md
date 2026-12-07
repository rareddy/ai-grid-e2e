---
command:
- get
summary: Show one resource, or list them.
examples:
- '# One resource, as the tenant user'
- ag get model opt-125m
- '# The same resource in the provider catalog'
- ag get model opt-125m --as provider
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
- --as
- provider
---

- `get` and `list` are the same command; without a name `get` lists.
- `-o json`, `-o yaml` or `-o name` change the output.
