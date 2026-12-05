---
command:
- logout
summary: Close local managed browser sessions.
examples:
- ag logout --session acme-alice
- ag logout --all
guides:
- tenant-authentication.md
---

Closes the named/default session, or all sessions in the configured environment with --all. --all and --session are exclusive. Acts immediately without --apply and reports session/NAME logged-out, or unchanged if it was already closed. A missing session exits 1 unless --ignore-not-found; --all with no sessions prints No resources found. This is local session cleanup, not global IdP logout or revocation of issued API keys. Omit --ephemeral.
