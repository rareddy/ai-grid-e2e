---
command:
- list
- api-keys
summary: Read api-keys in the selected scope.
examples:
- ag list api-keys
guides:
- resource-utilities.md
- api-keys.md
---

Uses the selected tenant identity, never a provider administrator. Reuses a verified named browser session or signs in using configured credentials. Browser authentication requires the ui extra and installed browser; see the authentication guides. Lists this user's selected key metadata only; neither secrets nor hashes are returned. Reading does not require a utility ownership receipt. Exact names must match uniquely; use an ID to disambiguate.
