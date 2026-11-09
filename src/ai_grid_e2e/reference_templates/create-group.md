---
command:
- create
- group
summary: Define a group in a company realm.
examples:
- ag create group research --realm acme-corp --dry-run
guides:
- groups.md
- command-identities.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Group
  metadata:
    name: research
    realm: acme-corp
manifest_options:
- --dry-run
---

Uses Keycloak administration credentials. Keycloak is the maintained reference customer IdP. User/group management is a permanent approved direct Keycloak exception; production customers bring their own IdP. See command identities. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Creates a directory definition; users select membership separately. Existing groups are discovered dynamically without synthetic additions.
