---
command:
- list
- models
summary: Read models in the selected scope.
examples:
- ag list models
guides:
- tenant-models.md
- provider-inventory.md
---

Tenant scope is the default; --as provider selects the provider catalog and its credentials. The selector chooses API/identity scope, not impersonation. Exact names must match uniquely; use an ID to disambiguate.
