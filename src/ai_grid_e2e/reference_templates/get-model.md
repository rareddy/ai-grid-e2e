---
command:
- get
- model
summary: Show a model.
examples:
- '# As the tenant user'
- ag get model opt-125m --session acme-alice
- '# In the provider catalog, with status'
- ag get model acme-opt-125m --as provider -o json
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
- tenant
- --session
- acme-alice
---

- Default `--as tenant` shows models the signed-in user can use. `--as provider` reads the platform catalog.
- After upgrading `ag`, log out and in once if tenant reads fail.
