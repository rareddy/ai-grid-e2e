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

Tenant browser sessions use the web Model endpoints API:
`/maas-portal/gen-ai/api/v1/aaa/models?sources=maas`. End-user bearer tokens use
`/maas-api/v1/models`. Only MaaS models visible to the tenant identity are requested.
After upgrading an existing browser worker, logout/login once using the same session
and TLS settings. See the tenant-models guide for commands.
