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

Uses the selected tenant identity, never a provider administrator. Reuses a session already signed in with ag login (or an --user-token-env end-user token); it never signs in itself, and a session that is not signed in is an error. Lists this user's selected key metadata only; neither secrets nor hashes are returned. Reading does not require a utility ownership receipt. Exact names must match uniquely; use an ID to disambiguate.
