---
command:
- list
- users
summary: Read users in the selected scope.
examples:
- ag list users --realm acme-corp
guides:
- users.md
- command-identities.md
---

Uses Keycloak administration credentials. Keycloak is the maintained reference customer IdP. User/group management is a permanent approved direct Keycloak exception; production customers bring their own IdP. See command identities.
