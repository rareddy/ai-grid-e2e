---
command:
- remove
- subscription
summary: Delete a subscription from the provider catalog.
examples:
- ag remove subscription acme-standard --organization acme-corp --dry-run
- ag remove subscription acme-standard --organization acme-corp --apply --confirm-subscription
  acme-corp/acme-standard
guides:
- subscriptions.md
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
- --dry-run
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. NAME is the generated subscription ID or the requested name (display-name annotation). Removal uses CPA only; shared Keycloak discovery/auth options are not needed. Requires ownership or explicit --allow-unmanaged, version checks and exact organization/name confirmation from the preview. Existing API keys can lose their subscription entitlement; this does not revoke/delete those keys. Typed deletion prompts require --interactive; otherwise provide the exact --confirm-* flag, even with a terminal attached.

The catalog version must be a positive integer; booleans and strings are refused.
