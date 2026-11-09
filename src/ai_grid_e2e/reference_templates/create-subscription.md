---
command:
- create
- subscription
summary: Create an organization subscription with model access and token limits.
examples:
- ag create subscription qe-standard --organization qe-company -i
- ag create subscription qe-standard --organization qe-company --group research --model
  opt-125m --token-limit 1000 --window 1m --dry-run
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

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Resolve the organization name/UUID through CPA first. The approved read-only Keycloak exception discovers linked realm groups and their broker claims; its credentials remain separate. Choices are dynamic. Repeat --group and --model as needed. Choose explicit --token-limit/--window or --unlimited. Saving the catalog does not establish quota/entitlement propagation.

Configure a limited directory reader before running: AI_GRID_DIRECTORY_READ_TOKEN,
a dedicated --token-env, or --client-id/--auth-realm/--client-secret-env. Read-only
lookup never falls back to the general admin token, admin password or bootstrap Secret.
