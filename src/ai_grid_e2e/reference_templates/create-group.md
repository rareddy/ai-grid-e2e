---
command:
- create
- group
summary: Define a group in a company realm.
examples:
- ag create group research --realm qe-company --dry-run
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

Uses Keycloak administration credentials. This existing user/group operation is a known deviation from the provider/tenant API boundary; see command identities. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Creates a directory definition; users select membership separately. Existing groups are discovered dynamically without synthetic additions.
