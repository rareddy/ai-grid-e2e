---
command:
- get
- sessions
summary: Read a sessions in the selected scope.
examples:
- ag get sessions
guides:
- tenant-authentication.md
---

Lists local managed browser-session metadata in the configured environment. No positional name is accepted; --session filters one identity. Does not initiate login and is not a product API inventory. Omit --ephemeral.
