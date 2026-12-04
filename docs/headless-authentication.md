# Headless login with Google Chrome

`ag login` can sign in through the normal Keycloak browser flow using a username
and password, without a token or desktop. Python Playwright controls installed Google
Chrome in headless mode. Model and API-key commands use the same shared login helper.
Account setup and Jenkins agent preparation below are manual prerequisites for now.

## Prerequisites

1. Install Python 3.11+, `uv`, and Google Chrome on each execution host. Install the
   project UI packages with `uv sync --frozen --extra dev --extra ui`. Chrome must
   run under the agent's ordinary user account with its sandbox and OS libraries.
   Check `google-chrome --version`. No display, personal Chrome profile, browser
   extension, MCP server or manually copied SSO token is required.
2. Configure the tenant gateway, trusted Keycloak origin and named identities using
   [shared configuration](cli/configuration.md#tenant-gateway-and-identity).

   `login-origin` is the HTTPS base address where the utility may enter credentials.
   Both the page and form submission must remain on this origin under `/realms/`.
   It can also be supplied with `--login-origin`. Controlled company realms must be
   hosted at that Keycloak origin. Other upstream hosts need a separate adapter.
3. Allow network access from the agent to the gateway and Keycloak. Set up
   [CA trust](cli/configuration.md#tls-and-private-files), including Chrome's trust store.
4. Provision the company realm/organization link, domain discovery or broker IdP
   alias, groups, users and required roles. Use the existing provisioning utilities.
   Supply the company email for identity-first discovery, or use `--login-idp ALIAS`
   with the broker alias and the company user's username. No administrator credential
   is used for this login.
5. Prepare enabled controlled test users with permanent passwords, verified emails
   and no pending password change, profile completion, consent, account-linking or
   other required action. Reference-IdP user provisioning marks email verified by
   default; shared-realm verification/trust is a separate platform concern. The
   supported forms are the standard English Keycloak username/password forms, with
   an optional identity-discovery screen. MFA, CAPTCHA and Google login are separate
   flows; this helper does not automate or disable those challenges.
6. Bind each user's password through a protected environment variable or Jenkins
   secret-text credential. Passwords are never command-line arguments or YAML values.
   Use distinct named sessions for each user and organization. Do not enable Playwright
   debug logging, traces, screenshots or video while entering credentials.
7. Give each Jenkins build a private writable workspace/state directory, local Unix
   socket support, and access to temporary browser storage. Set `AG_BROWSER_SESSION_DIR`
   to a build-specific private directory. Keep `.state/`, `.logs/` and `.secrets/`
   out of public build artifacts. Arrange cleanup with `ag logout --all` for each
   environment used by the job. After upgrading the utility, close existing workers
   before using new login features.

If using Playwright's bundled Chromium instead of Chrome, install it separately:
`uv run --extra ui python -m playwright install --with-deps chromium`, then pass
`--browser chromium`. Browser installation and account provisioning are not automated
by this repository.

## Sign in and reuse the session

For a local shell, collect the password without putting it in shell history:

```bash
read -rsp 'Alice password: ' ACME_ALICE_PASSWORD; echo
export ACME_ALICE_PASSWORD

uv run --extra ui ag login --session acme-alice

uv run --extra ui ag get models --session acme-alice
```

The session name selects its `tenant.identities` entry. You can instead supply
`--username` and `--password-env` explicitly. A matching live session can be reused
while its password variable is unset; a new or expired login needs that variable.
Listing/logout never require passwords. In Jenkins, bind `ACME_ALICE_PASSWORD` from the
credential store instead of using `read`. For explicit credentials and a broker alias:

```bash
uv run --extra ui ag login --session acme-bob \
  --username bob --password-env ACME_BOB_PASSWORD --login-idp acme-corp
```

The broker alias is the IdP alias in the shared realm, not necessarily the company
realm's name. `--login-timeout SECONDS` changes the bounded login wait. `--headed`
shows the automated browser for local inspection; it needs a desktop.

You can also give the same credential options directly to `ag get models` or API-key
commands. At the start of a command, an expired or missing session can then log in
headlessly again. Without credentials, non-interactive commands require an already
live verified session or an explicit end-user SSO token. No resource mutation is
retried after an authentication/transport failure during that operation.

The backend `/whoami` response verifies the subject before reuse and every API request.
The session also binds the supplied username, login origin and IdP selector after a
successful automatic login. A different selection must use a different session name.
An existing manual session is reauthenticated before binding supplied credentials.
The current endpoint does not expose issuer/organization; neither is independently
validated by the helper. Future pytest fixtures must still isolate browser contexts
and check organization effects through supported product contracts.

```bash
uv run ag get sessions
uv run ag logout --session acme-alice
uv run ag logout --all
unset ACME_ALICE_PASSWORD
```

Logout closes local browsers/workers; it does not revoke API keys or terminate other
SSO sessions. Passwords are passed only to the private local worker for login and are
not saved in metadata. Browser cookies are not exported. External-IdP adapters and
automated provisioning of these prerequisites remain future work.

Offline checks support T-UI-01 / RHAI-19931 (P0, Auto, U-T-A1), TA-01 / RHAI-17179
(P0, Partial, U-TA-A), and T-UI-03 / RHAI-17180 (P0, Auto, U-T-A1). They do not execute
those product acceptance cases. The [test plan](../../ai-grid-work-notes/reference/ai-grid-test-plan.md)
and [Jira mapping](../../ai-grid-work-notes/reference/ai-grid-test-plan-jira.md) remain authoritative.


## Interactive defaults

Omit `-i` for automated execution. To confirm or edit configured login settings:

```bash
uv run --extra ui ag login --session acme-alice -i
```

Interactive mode uses an already signed-in session without any questions. Otherwise it
offers configuration defaults for the selected session; accept them or edit the
username. It asks for the gateway or Keycloak origin only when neither configuration
nor flags supply them, never for a company IdP alias (the shared realm finds it from the
email domain) or a password variable (`password-env` from configuration or
`--password-env` is used when set). It uses masked input (one `*` per character) when a
password is not available from that variable. The password is never saved to config,
metadata, audit or replay commands. Choose `browser` for manual Google/MFA federation.
A different identity still needs a different session alias once an alias is bound.
