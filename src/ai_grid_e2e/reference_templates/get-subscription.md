---
command:
- get
- subscription
summary: Read a subscription in the selected scope.
examples:
- ag get subscription acme-standard
guides:
- tenant-subscriptions.md
- provider-inventory.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Subscription
  metadata:
    name: acme-standard
    organization: acme-corp
  spec:
    groups:
    - research
    models:
    - opt-125m
    tokenLimit: 1000
    window: 1m
manifest_options:
- --as
- tenant
- --session
- acme-alice
---

Tenant scope defaults to the authenticated domain admin's administered inventory. --as provider reads the platform catalog. API-key creation uses personal eligible subscriptions, which can differ from this administered inventory. Exact names must match uniquely; use an ID to disambiguate. With --as provider, NAME is the generated subscription ID or the requested name kept in the display-name annotation.
