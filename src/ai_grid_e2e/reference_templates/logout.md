---
command:
- logout
summary: Close tenant browser sessions.
examples:
- '# Close one session'
- ag logout --session acme-alice
- '# Close every session for this environment'
- ag logout --all
---

- Closes the local browser session only; it does not revoke API keys or end SSO elsewhere.
- A missing session is an error unless you add `--ignore-not-found`.
