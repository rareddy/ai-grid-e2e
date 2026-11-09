---
command:
- login
summary: Open or reuse an isolated tenant browser session.
examples:
- ag login --session company-admin -i
- ag login --session company-admin
guides:
- tenant-authentication.md
- headless-authentication.md
---

Uses the selected tenant identity, never a provider administrator. Reuses a verified named browser session or signs in using configured credentials. Browser authentication requires the ui extra and installed browser; see the authentication guides. Automated username/password login requires a configured trusted Keycloak origin and a password environment-variable reference. Interactive federation can complete Google/MFA login. ag login requires persistent browser sessions and does not accept --user-token-env or --ephemeral.
