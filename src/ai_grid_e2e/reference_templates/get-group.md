---
command:
- get
- group
summary: Read a group in the selected scope.
examples:
- ag get group research --realm acme-corp
guides:
- groups.md
- command-identities.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Group
  metadata:
    name: research
    realm: acme-corp
manifest_options: []
---

Uses Keycloak administration credentials. Keycloak is the maintained reference customer IdP. User/group management is a permanent approved direct Keycloak exception; production customers bring their own IdP. See command identities.
