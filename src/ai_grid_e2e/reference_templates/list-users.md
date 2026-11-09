---
command:
- list
- users
summary: Read users in the selected scope.
examples:
- ag list users --realm qe-company
guides:
- users.md
- command-identities.md
---

Uses Keycloak administration credentials. This existing user/group operation is a known deviation from the provider/tenant API boundary; see command identities.
