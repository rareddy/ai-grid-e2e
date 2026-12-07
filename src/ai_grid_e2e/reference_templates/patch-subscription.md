---
command:
- patch
- subscription
summary: Change a subscription's groups, models, limits or priority.
examples:
- '# Change the priority'
- ag patch subscription acme-standard -p '{"spec":{"priority":1}}'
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

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- JSON merge patch: objects merge, arrays replace, `null` deletes. Give `-p` or `--patch-file`, not both.
- Fails on a concurrent change (version lock) and verifies the saved fields; it does not wait for serving.
- Patchable: `spec.owner` users/groups, `spec.modelRefs` (with token limits) and `spec.priority`. Changes apply to existing API keys.
