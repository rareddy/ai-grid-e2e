---
command:
- get
- organization
summary: Show an organization.
examples:
- ag get organization acme-corp
- ag get organization acme-corp -o yaml
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Organization
  metadata:
    name: acme-corp
  spec:
    realm: acme-corp
    domains:
    - acme.corp
    clientSecretName: acme-corp-broker
manifest_options: []
---

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
