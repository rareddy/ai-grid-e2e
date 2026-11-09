---
command:
- logout
summary: Close local managed browser sessions.
examples:
- ag logout --session company-admin
- ag logout --all
guides:
- tenant-authentication.md
---

Closes the named/default session, or all sessions in the configured environment with --all. --all and --session are exclusive. This is local session cleanup, not global IdP logout or revocation of issued API keys. Omit --ephemeral.
