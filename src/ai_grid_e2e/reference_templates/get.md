---
command:
- get
summary: Read a resource by exact name or ID in the selected identity's scope.
examples:
- ag get model opt-125m
- ag get model opt-125m --as provider
guides: []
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
- --as
- provider
---

get and list share a parser. A missing name performs a collection read for resources that support it; use list for collection examples. organization-members requires an organization name/ID. sessions reads local browser metadata.
