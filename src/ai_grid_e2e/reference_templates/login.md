---
command:
- login
summary: Open or reuse an isolated tenant browser session.
examples:
- ag login --session acme-alice -i
- ag login --session acme-alice
guides:
- tenant-authentication.md
- headless-authentication.md
---

Uses the selected tenant identity, never a provider administrator. Reuses a verified named browser session or signs in using configured credentials. Browser authentication requires the ui extra and installed browser; see the authentication guides. Automated username/password login requires a configured trusted Keycloak origin and a password environment-variable reference. Interactive federation can complete Google/MFA login. ag login requires persistent browser sessions and does not accept --user-token-env or --ephemeral. It acts immediately without --apply and reports session/NAME signed-in, or unchanged when the session was already signed in; -o json adds the verified subject. If the session is running with other TLS or network settings (for example --insecure added), login logs it out and signs in again; -v says so on stderr. A failed login stops its browser worker.

Without -i, a new session needs a matching tenant.identities entry (username and
password-env), or explicit --username/--password-env options, and the referenced
password variable must be exported in the invoking shell. A session alias alone
does not identify the company user. A live matching session can be reused.
Use -i to collect login details or choose manual portal SSO; automated commands
do not open an interactive login as a fallback. See the headless login guide for
a copyable setup and the shared configuration page for the identity schema.

With -i, an already signed-in session is used without questions. Otherwise
interactive login asks for the sign-in method, including after accepting saved
settings; press Enter to accept password for automatic credential
entry. Type browser to sign in yourself on the website without a terminal password
prompt. Without -i, configured automatic login remains the default.
