---
command:
- login
summary: Sign in as a tenant user.
examples:
- '# Sign in, confirming saved settings (choose password or browser)'
- ag login --session acme-alice -i
- '# Sign in unattended with the configured username and password variable'
- ag login --session acme-alice
- '# Sign in with explicit credentials'
- ag login --session acme-bob --username bob@acme.corp --password-env ACME_BOB_PASSWORD
---

- The only command that signs in. Other tenant commands reuse the session by name.
- Already signed in? It reports `session/NAME unchanged` and asks nothing.
- `password` fills the Keycloak form in headless Chrome; `browser` opens a window for you (Google, MFA).
- Unattended login needs `username` and `password-env` in `tenant.identities.NAME` (or the flags), the password variable exported, and `login-origin` set.
- Logging in again with different TLS settings (for example adding `--insecure`) replaces the running session; `-v` says so.
- Needs the `ui` extra: `uv run --extra ui ag login …`.
