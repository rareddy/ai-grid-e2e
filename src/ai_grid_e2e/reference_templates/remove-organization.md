---
command:
- remove
- organization
summary: Delete an organization through the provider Tenants API.
examples:
- ag remove organization qe-company --dry-run
guides:
- organizations.md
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
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Confirm the exact UUID with --confirm-organization UUID. Requires a local ownership receipt or explicit --allow-unmanaged, positive version, and no subscriptions or members. Protected system/seeded organizations cannot be removed. If ListMembers is unsupported, deletion is blocked. Preserves the upstream realm, identities, broker client and Secret. Verifies catalog absence.
