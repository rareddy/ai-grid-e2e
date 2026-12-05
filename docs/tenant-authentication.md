# Shared tenant authentication

API-key creation/removal and tenant model/subscription discovery use `tenant_connection.py`
for end-user authentication and session reuse; `tenant_auth.py` adapts CLI arguments.
Configuration is shared by all utilities;
see [shared configuration](cli/configuration.md). `TenantAPI` in `tenant.py`
accepts an explicit client and implements resource operations. All current browser
utilities use this shared connection; new browser-backed tenant commands should too.
Provisioning administrator and provider-console credentials stay separate. There is
no cluster-admin fallback or mutable global current user. Python fixtures can use
[tenant environment resolution](automation.md#tenant-environment-resolution) to load
identities and open the same transport without CLI arguments.

## Named browser sessions

Install the Python `ui` extra and matching Playwright Chromium once, then sign in:

```bash
uv sync --frozen --extra dev --extra ui
uv run --extra ui python -m playwright install chromium
uv run --extra ui ag login --session acme-alice -i
uv run --extra ui ag get models --session acme-alice
uv run --extra ui ag create api-key alice-inference --session acme-alice --interactive
```

Without `--interactive`/`-i`, commands run automatically using the selected
`tenant.identities` entry and gateway settings. They reuse a verified live session or
log in headlessly through installed Google Chrome with configured credential references.
There is no separate non-interactive flag and no terminal-based mode detection.

With `-i`, a session that is already signed in is used without any login questions. Otherwise the command offers the configured login details for confirmation. Accept
them, then choose a sign-in method (the gateway is asked only when neither configuration
nor `--tenant-url` supplies it): press Enter for `password`
(the interactive default) for automatic login, or type `browser` to sign in
yourself on the website.
Accepting saved settings does not skip this choice. Password login can also edit
the username. It doesn't ask for a password variable: a configured `password-env` or
`--password-env` is used, otherwise the password is read with masked input. The trusted Keycloak origin is asked
only when neither configuration nor `--login-origin` supplies it: automatic login
types credentials only on pages at that exact origin. It does not
ask for a company IdP: the shared realm finds it from the email domain, which is the
domain on the CPA organization (for example `alice@coke.com` → `coke`). A configured
`login-idp` or `--login-idp` is kept, not asked. Missing passwords use masked terminal input (one `*` per character) and remain in memory only;
manual browser login does not collect a password in the terminal. With no configured
details, interactive mode collects them. Selecting `browser` opens manual federation,
including Google/MFA when configured. The command detects the return to the portal and verifies `/whoami`;
no Enter acknowledgement is needed.

`--login-idp ALIAS` selects the broker company; `--headed` shows automatic login.
Explicit credential flags override config. Listing and logout do not need the
configured password. See [setup prerequisites](headless-authentication.md).

The browser stays open after the command. Each alias owns a separate worker/browser
context, scoped to the resolved environment file, selected environment context and
tenant gateway. Omitted `--session` selects `default`. Select another alias for another
user; a name is a local selector, not a username or role assignment.

The first verified server subject pins the alias. The worker verifies `/whoami` before
reuse and every forwarded API request. A different subject closes the browser and
fails before forwarding the resource request. Identity bindings survive logout/restart;
use another alias for a different user. The current endpoint does not expose issuer
or organization, so this does not independently verify either one.

```bash
uv run ag get sessions
uv run ag get sessions --session acme-alice --output json
uv run ag logout --session acme-alice
uv run ag logout --all
```

Listing and logout apply to the selected environment/gateway. Listing does not open
a browser and sorts sessions by name. Logout of a missing session exits 1 unless
`--ignore-not-found` is given. States include authenticated, expired, closed and busy/unavailable. Logout
closes the local context/window and worker; it does not revoke keys, end sessions in
other browsers or perform server-wide SSO logout. A closed window can be reopened
with interactive login as the same subject. Browser exit/reboot requires login again.

Only `ag login` signs in. Other tenant commands (`create/get/remove api-key`, tenant
`get models/subscriptions`, `get usage --as tenant`) reuse the `--session` signed in
with it, or an end-user token, and never sign in themselves: a missing, closed or
expired session fails with `Session "NAME" is not signed in`. Sign-in options
(`--username`, `--password-env`, `--login-origin`, `--login-idp`, `--browser`,
`--headed`, `--login-timeout`) exist only on `ag login`. All tenant commands require
explicit `-i` for prompts. The Python library (`open_tenant`) can still sign in,
including in a fresh ephemeral browser, so test suites can use their own users.

## Storage, transport and TLS

Workers use private Unix sockets (0600) in `/tmp/ag-browser-UID/` (0700), with no CDP
or TCP debugging port. Commands lease a session serially; separate aliases operate
independently. Only requests to the selected gateway's portal API are forwarded;
redirects and paths outside that API are rejected. Resource writes are never retried
automatically after failure or uncertain completion.

Private metadata under gitignored `.state/browser-sessions/` contains the scope,
alias, TLS/browser options, verified subject, automatic-login selector and last-verification time. Override its root
with `AG_BROWSER_SESSION_DIR` for isolated jobs. The utility does not export passwords,
tokens, cookies or storage state. Chromium uses temporary browser data during the
worker lifetime; keep the host and its temporary storage private. Audit events exclude
worker payloads and browser output. No browser MCP server or new dependency is needed.

Use the same TLS settings for login and reuse: other commands refuse a running session
whose TLS or network settings differ. `ag login` with the same session name and new
settings logs out the old session first and signs in again; `-v` reports that on
stderr. A login that fails stops its browser worker unless the session already had a
signed-in user, so a failed attempt leaves no browser running.

Without `AG_BROWSER_SESSION_DIR`, `AG_STATE_DIR/browser-sessions` supplies the metadata
root; the unchanged fallback is `.state/browser-sessions` in the working directory.
Set absolute roots when invoking commands from multiple directories.

## Explicit clients and token mode

```python
from ai_grid_e2e.tenant_connection import user_connection

settings = {
    "url": "https://maas.apps.example.com",
    "environment_scope": "acme-staging",
    "session": "acme-alice",
}
with user_connection(settings, interactive=False) as alice:
    models = alice.models()
```

Choose a separate alias/client for Bob's actions. Prefer the environment-based
factory above when configured resource protections must be applied automatically.

For direct API access, supply `--user-token-env ACME_ALICE_SSO_TOKEN` with a valid end-user
SSO token. Token connections use separate HTTP clients and do not reuse browser cookies.
An explicit `--session` conflicts with `--user-token-env` and overrides a configured
token reference. A missing or rejected token fails; it never falls back to sign-in or
to an arbitrary cached identity.
HTTP 403 and transport failures do not trigger login. See the
[headless login prerequisites](headless-authentication.md) for CI setup.

Common options include `--environment`, `--environment-context`, `--tenant-url`,
`--tenant-ca-file`, `--session`, `--user-token-env`, `--interactive`, `--insecure`, and
optional GET-only `--discovery-context`; `ag login` adds the sign-in options above
(`--login-timeout SECONDS` defaults to 300). The gateway defaults to the selected `tenant.url`.
