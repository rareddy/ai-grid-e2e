---
command:
- patch
- subscription
summary: Patch a provider subscription using restricted JSON merge semantics.
examples:
- ag patch subscription acme-standard -p '{"spec":{"priority":1}}'
guides:
- resource-utilities.md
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
- --patch
- '{"spec":{"priority":1}}'
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. NAME is the generated subscription ID or the requested name (display-name annotation). Supports spec.owner users/groups, spec.modelRefs including token limits, and spec.priority. Arrays replace completely. Preserves organization binding. Updates can affect existing API keys. Supply exactly one of --patch/-p or --patch-file. Uses optimistic version locking and saved-field readback, not serving convergence checks. Preview omits values; review the patch file before applying.
