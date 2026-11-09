"""Shared end-user tenant sign-in and connection arguments.

No administrator token fallback. Named browser workers retain isolated sessions;
resource operations accept an explicit client rather than choosing a global user.
"""

import importlib
import os
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from typing import Any
from urllib.parse import urlsplit

import httpx

from ai_grid_e2e.audit import event
from ai_grid_e2e.connections import http_client, tls_context
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.policy import protection_scope
from ai_grid_e2e.tenant import TenantAPI, TenantAuthenticationError


def browser_credentials(
    config: dict[str, Any], *, require_password: bool = True
) -> dict[str, str] | None:
    if not config.get("username"):
        return None
    supplied = config.get("password_input")
    variable = config.get("password_env")
    password = supplied.value if supplied is not None else os.environ.get(variable or "", "")
    if not password and require_password:
        raise AgError("Set the referenced end-user password environment variable.")
    return {
        "username": config["username"],
        "password": password,
        "origin": config["login_origin"],
        "idp": config.get("login_idp") or "",
    }


@contextmanager
def user_connection(config: dict[str, Any], *, interactive: bool) -> Iterator[TenantAPI]:
    """Scope resolved environment protections for every existing tenant transport."""
    with ExitStack() as stack:
        if "protections" in config:
            stack.enter_context(protection_scope(config["protections"]))
        with _user_connection(config, interactive=interactive) as api:
            yield api


@contextmanager
def _user_connection(config: dict[str, Any], *, interactive: bool) -> Iterator[TenantAPI]:
    if config.get("username") and config.get("user_token_env"):
        raise AgError("Select username/password or an end-user token, not both.")
    insecure = bool(config.get("insecure", False))
    event("tenant_tls", verify_certificates=not insecure)
    if insecure:
        print(
            "Warning: HTTPS certificate verification disabled for this tenant session.",
            file=sys.stderr,
        )
    variable = config.get("user_token_env")
    if variable and not os.environ.get(variable, "").strip() and interactive:
        event("tenant_login_required", reason="user_token_missing")
        print("No user token is available; opening sign-in.", file=sys.stderr)
        variable = None
    if variable:
        token = os.environ.get(variable, "").strip()
        if not token or token.startswith(("sk-oai-", "sha256~")):
            raise AgError("Set the referenced variable to an end-user SSO token.")
        try:
            trust = tls_context(config.get("ca_file"), insecure=insecure, label="trusted tenant")
            with http_client(headers={"Authorization": "Bearer " + token}, verify=trust) as http:
                api = TenantAPI(http, config["url"])
                try:
                    api.authenticate()
                except TenantAuthenticationError:
                    if not interactive:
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
    if not config.get("ephemeral", False):
        from ai_grid_e2e.browser_sessions import managed_browser_session

        with managed_browser_session(config, interactive=interactive) as request:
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
    try:
        playwright = importlib.import_module("playwright.sync_api")
    except ImportError:
        raise AgError(
            "Browser login needs: pip install -e '.[ui]' and python -m playwright install chromium."
        ) from None
    # Fresh browser, no persisted cookies, token extraction, screenshots or traces.
    # Browser uses OS trust; a custom CA for HTTPX does not change Chromium's trust store.
    if config.get("ca_file") and not insecure:
        print("For browser SSO, also trust the tenant/Keycloak CA in Chromium.", file=sys.stderr)
    with playwright.sync_playwright() as runtime:
        try:
            options: dict[str, Any] = {"headless": automatic and not config.get("headed", False)}
            channel = config.get("browser", "chrome" if automatic else "chromium")
            if channel == "chrome":
                options["channel"] = "chrome"
            browser = runtime.chromium.launch(**options)
        except Exception as error:
            raise browser_error(error, launching=True) from None
        context = None
        try:
            try:
                context = browser.new_context(**({"ignore_https_errors": True} if insecure else {}))
                page = context.new_page()
                from ai_grid_e2e.browser_login import navigate_login

                navigate_login(
                    page,
                    config["url"],
                    credentials=credentials,
                    timeout=config.get("login_timeout", 300) * 1000,
                )
            except Exception as error:
                raise browser_error(error, launching=False) from None
            if not credentials:
                print(
                    "Log in through your company identity provider. Waiting for sign-in...",
                    file=sys.stderr,
                )
            api = TenantAPI(context.request, config["url"], portal=True)
            if credentials:
                from ai_grid_e2e.browser_login import automatic_login

                automatic_login(page, api, credentials, timeout=config.get("login_timeout", 300))
                credentials.clear()
            else:
                wait_for_login(page, api, timeout_seconds=config.get("login_timeout", 300))
            yield api
        finally:
            if credentials:
                credentials.clear()
            try:
                if context is not None:
                    context.close()
            finally:
                browser.close()


def wait_for_login(page: Any, api: TenantAPI, *, timeout_seconds: int = 300) -> None:
    """Wait for a portal navigation event, then verify the authenticated identity."""
    if not isinstance(timeout_seconds, int) or timeout_seconds <= 0:
        raise AgError("Browser login timeout must be a positive number of seconds.")
    target = urlsplit(api.origin)

    def is_portal(url: str) -> bool:
        parsed = urlsplit(url)
        return (
            parsed.scheme == target.scheme
            and parsed.hostname == target.hostname
            and (parsed.port or 443) == (target.port or 443)
            and (parsed.path == "/maas-portal" or parsed.path.startswith("/maas-portal/"))
        )

    event("tenant_login_wait", timeout_seconds=timeout_seconds)
    try:
        page.wait_for_url(is_portal, timeout=timeout_seconds * 1000, wait_until="domcontentloaded")
    except Exception as error:
        # Playwright is optional; do not import it or expose OAuth URLs in errors.
        if type(error).__name__ == "TimeoutError":
            raise AgError(
                "Timed out waiting for tenant sign-in. Complete company login or increase "
                "login_timeout and retry."
            ) from None
        raise AgError(
            "Browser sign-in was interrupted; keep the login window open until sign-in completes."
        ) from None
    api.authenticate()
    event("tenant_login_complete", user_subject=api.identity["sub"])
    print("Sign-in detected.", file=sys.stderr)


def browser_error(error: Exception, *, launching: bool) -> AgError:
    """Classify startup failures without exposing browser URLs or OAuth query strings."""
    detail = str(error)
    if launching:
        if "chrome" in detail.lower() and "not found" in detail.lower():
            return AgError(
                "Google Chrome is not installed. Install Chrome on this host, "
                "or select browser=chromium and install Playwright Chromium."
            )
        if "Executable doesn't exist" in detail:
            return AgError(
                "Playwright Chromium is not installed for this environment. Run: "
                "uv run --extra ui python -m playwright install chromium"
            )
        if "Missing X server" in detail or "$DISPLAY" in detail:
            return AgError(
                "Interactive browser login needs a graphical desktop. "
                "For headless execution, configure username/password login "
                "or an end-user SSO token."
            )
        return AgError("Cannot launch Chromium; check browser installation and system libraries.")
    if "ERR_CERT_COMMON_NAME_INVALID" in detail:
        return AgError(
            "The login endpoint's certificate does not match its hostname. "
            "Check tenant.url and the gateway/Keycloak certificates."
        )
    if "ERR_CERT_AUTHORITY_INVALID" in detail:
        return AgError(
            "Chromium does not trust the login endpoint's certificate authority. "
            "Check the endpoint hostname and certificate chain before adding browser CA trust."
        )
    return AgError("Cannot load the tenant login page; check portal connectivity and TLS.")
