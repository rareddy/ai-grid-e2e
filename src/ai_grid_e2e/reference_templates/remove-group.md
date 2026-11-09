---
command:
- remove
- group
summary: Remove an empty company realm group.
examples:
- ag remove group research --realm qe-company --dry-run
guides:
- groups.md
- command-identities.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Group
  metadata:
    name: research
    realm: qe-company
manifest_options:
- --dry-run
---

Uses Keycloak administration credentials. This existing user/group operation is a known deviation from the provider/tenant API boundary; see command identities. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Requires ownership or explicit --allow-unmanaged and --confirm-group REALM/GROUP for automated deletion. Refuses members or subgroups.
