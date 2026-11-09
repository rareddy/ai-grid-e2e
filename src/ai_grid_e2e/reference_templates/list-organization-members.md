---
command:
- list
- organization-members
summary: Read organization-members in the selected scope.
examples:
- ag list organization-members qe-company
guides:
- resource-utilities.md
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. NAME/ID identifies the organization, not a member. Requires provider Tenants/ListMembers support; the inspected deployment returned HTTP 404. Missing support is reported without expanding directory groups or falling back to another API. Exact names must match uniquely; use an ID to disambiguate.
