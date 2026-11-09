---
command:
- list
- groups
summary: Read groups in the selected scope.
examples:
- ag list groups --realm qe-company
guides:
- groups.md
- command-identities.md
---

Uses Keycloak administration credentials. This existing user/group operation is a known deviation from the provider/tenant API boundary; see command identities.
