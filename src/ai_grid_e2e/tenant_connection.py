"""Shared end-user tenant sign-in and connection arguments.

No administrator token fallback. Named browser workers retain isolated sessions;
resource operations accept an explicit client rather than choosing a global user.
"""

import os
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager

import httpx

from ai_grid_e2e import browser_login
from ai_grid_e2e.audit import event
from ai_grid_e2e.browser_login import (
    browser_credentials as browser_credentials,
)
from ai_grid_e2e.browser_login import (
    browser_error as browser_error,
)
from ai_grid_e2e.browser_login import (
    wait_for_login as wait_for_login,
)
from ai_grid_e2e.connections import http_client, tls_context
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.network import NetworkPolicy
from ai_grid_e2e.policy import protection_scope
from ai_grid_e2e.tenant import TenantAPI, TenantAuthenticationError
from ai_grid_e2e.tenant_target import TenantTarget


@contextmanager
def user_connection(
    config: TenantTarget, *, interactive: bool, sign_in: bool = False
) -> Iterator[TenantAPI]:
    """Scope resolved environment protections for every existing tenant transport.

    Without ``sign_in`` (every CLI command except ``ag login``) the connection uses an
    end-user token reference or a session already signed in; it never signs in.
    """
    with ExitStack() as stack:
        if "protections" in config:
            stack.enter_context(protection_scope(config["protections"]))
        with _user_connection(config, interactive=interactive, sign_in=sign_in) as api:
            yield api


@contextmanager
def _user_connection(
    config: TenantTarget, *, interactive: bool, sign_in: bool = False
) -> Iterator[TenantAPI]:
    if config.get("username") and config.get("user_token_env"):
        raise AgError("Select username/password or an end-user token, not both.")
    insecure = bool(config.get("insecure", False))
    event("tenant_tls", verify_certificates=not insecure)
    variable = config.get("user_token_env")
    if variable and not os.environ.get(variable, "").strip() and interactive and sign_in:
        event("tenant_login_required", reason="user_token_missing")
        print("No user token is available; opening sign-in.", file=sys.stderr)
        variable = None
    if variable:
        token = os.environ.get(variable, "").strip()
        if not token or token.startswith(("sk-oai-", "sha256~")):
            raise AgError("Set the referenced variable to an end-user SSO token.")
        try:
            trust = tls_context(config.get("ca_file"), insecure=insecure, label="trusted tenant")
            with http_client(
                headers={"Authorization": "Bearer " + token},
                verify=trust,
                network=config.get("network"),
            ) as http:
                api = TenantAPI(http, config["url"])
                try:
                    api.authenticate()
                except TenantAuthenticationError:
                    if not (interactive and sign_in):
                        raise
                    event("tenant_login_required", reason="user_token_rejected")
                    print("User session expired or was rejected; opening sign-in.", file=sys.stderr)
                else:
                    yield api
                    return
        except (OSError, ValueError, httpx.HTTPError):
            raise AgError(
                "Cannot connect as end user; check token, endpoint and CA trust."
            ) from None
    # A rejected token does not tell us which cached browser identity was intended.
    # Keep that fallback fresh; --session explicitly selects persistent browser auth.
    if config.get("user_token_env"):
        config = {**config, "ephemeral": True}
    if not sign_in and config.get("ephemeral", False):
        raise AgError(
            "An ephemeral browser signs in within the command; reuse a signed-in session."
        )
    if not config.get("ephemeral", False):
        from ai_grid_e2e.browser_sessions import managed_browser_session

        with managed_browser_session(config, interactive=interactive, sign_in=sign_in) as request:
            api = TenantAPI(request, config["url"], portal=True)
            api.authenticate()
            yield api
        return
    automatic = bool(config.get("username"))
    credentials = browser_credentials(config)
    if not interactive and not automatic:
        raise AgError(
            "Use interactive portal SSO or configure an end-user token for unattended runs."
        )
    # Fresh browser, no saved cookies or extracted tokens; caller owns its lifetime.
    if config.get("ca_file") and not insecure:
        print("For browser SSO, also trust the tenant/Keycloak CA in Chromium.", file=sys.stderr)
    playwright = browser_login.load_playwright()
    with playwright.sync_playwright() as runtime:
        login = None
        try:
            login = browser_login.launch_browser(
                runtime,
                config["url"],
                headless=automatic and not config.get("headed", False),
                channel=config.get("browser", "chrome" if automatic else "chromium"),
                insecure=insecure,
                proxy=NetworkPolicy.resolve(config.get("network")).browser_proxy(),
            )
            browser_login.sign_in(
                login.page,
                login.api,
                credentials=credentials,
                timeout=config.get("login_timeout", 300),
            )
            if credentials:
                credentials.clear()
            yield login.api
        finally:
            if credentials:
                credentials.clear()
            if login is not None:
                try:
                    login.context.close()
                finally:
                    login.browser.close()
