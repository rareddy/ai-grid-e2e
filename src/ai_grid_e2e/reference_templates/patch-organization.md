---
command:
- patch
- organization
summary: Patch a provider organization using restricted JSON merge semantics.
examples:
- ag patch organization qe-company -p '{"spec":{"domains":["company.test"]}}'
guides:
- resource-utilities.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Organization
  metadata:
    name: qe-company
  spec:
    realm: qe-company
    domains:
    - company.test
    clientSecretName: qe-company-broker
manifest_options:
- --dry-run
- --patch
- '{"spec":{"domains":["company.test"]}}'
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Supports metadata.name (lowercase DNS name) and spec.domains. Does not patch IdP configuration or organization identity. Protects seeded/shared organizations. Supply exactly one of --patch/-p or --patch-file. Uses optimistic version locking and saved-field readback, not serving convergence checks. Preview omits values; review the patch file before applying.
