---
command:
- get
- subscription
summary: Show a subscription.
examples:
- '# Subscriptions you administer (tenant admin)'
- ag get subscription acme-standard --session acme-admin
- '# The provider catalog entry'
- ag get subscription acme-standard --as provider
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

- Default `--as tenant`: subscriptions the signed-in admin administers. `--as provider`: the platform catalog.
- Keys can only use subscriptions the user belongs to, which may differ from what an admin sees.
