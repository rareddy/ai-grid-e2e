---
command:
- remove
- subscription
summary: Delete a subscription from the provider catalog.
examples:
- ag remove subscription qe-standard --organization qe-company --dry-run
- ag remove subscription qe-standard --organization qe-company --apply --confirm-subscription
  qe-company/qe-standard
guides:
- subscriptions.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Subscription
  metadata:
    name: qe-standard
    organization: qe-company
  spec:
    groups:
    - research
    models:
    - opt-125m
    tokenLimit: 1000
    window: 1m
manifest_options:
- --dry-run
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Removal uses CPA only; shared Keycloak discovery/auth options are not needed. Requires ownership or explicit --allow-unmanaged, version checks and exact organization/name confirmation from the preview. Existing API keys can lose their subscription entitlement; this does not revoke/delete those keys.
