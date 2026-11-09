---
command:
- list
- subscriptions
summary: Read subscriptions in the selected scope.
examples:
- ag list subscriptions
guides:
- tenant-subscriptions.md
- provider-inventory.md
---

Tenant scope defaults to the authenticated domain admin's administered inventory. --as provider reads the platform catalog. API-key creation uses personal eligible subscriptions, which can differ from this administered inventory. Exact names must match uniquely; use an ID to disambiguate.
