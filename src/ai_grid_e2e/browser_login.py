"""Controlled Keycloak form login shared by headed and headless browser connections."""

import importlib
import os
import re
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ai_grid_e2e.audit import event
from ai_grid_e2e.cluster_discovery import base_url
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.tenant import TenantAPI


def login_origin(value: str) -> str:
    result = base_url(value)
    if urlsplit(result).path:
        raise AgError("Login origin must be an HTTPS origin without a path.")
    return result


def navigate_login(
    page: Any, tenant_url: str, *, credentials: dict[str, str] | None, timeout: int
) -> None:
    """Use the portal's real OAuth flow; optionally select its configured broker alias."""

    def select_provider(route: Any) -> None:
        parsed = urlsplit(route.request.url)
        if (
            credentials
            and f"{parsed.scheme}://{parsed.netloc}" == credentials["origin"]
            and re.fullmatch(r"/realms/[^/]+/protocol/openid-connect/auth", parsed.path)
        ):
            query = [(key, value) for key, value in parse_qsl(parsed.query) if key != "kc_idp_hint"]
            query.append(("kc_idp_hint", credentials["idp"]))
            route.continue_(url=urlunsplit(parsed._replace(query=urlencode(query))))
        else:
            route.continue_()

    hinted = bool(credentials and credentials.get("idp"))
    if hinted:
        page.route("**/*", select_provider)
    try:
        page.goto(
            tenant_url + "/maas-portal/?devFeatureFlags=grid=true",
            timeout=timeout,
            wait_until="domcontentloaded",
        )
    finally:
        if hinted:
            page.unroute("**/*", select_provider)


class KeycloakLoginPage:
    """English Keycloak username/password and identity-first forms.

    Credentials are entered only on the explicitly trusted HTTPS Keycloak origin.
    Other IdPs, account linking and required-action forms need their own adapters.
    """

    def __init__(self, page: Any, trusted_origin: str, *, timeout_seconds: int) -> None:
        self.page = page
        self.origin = login_origin(trusted_origin)
        self.deadline = time.monotonic() + timeout_seconds
        self.stage = "login page"

    def remaining(self) -> int:
        remaining = int((self.deadline - time.monotonic()) * 1000)
        if remaining <= 0:
            raise AgError("Automatic login timed out; check credentials and account readiness.")
        return remaining

    def check_target(self, field: Any) -> None:
        parsed = urlsplit(self.page.url)
        action = urlsplit(field.evaluate("element => element.form?.action || ''"))
        for target in (parsed, action):
            if f"{target.scheme}://{target.netloc}" != self.origin or not target.path.startswith(
                "/realms/"
            ):
                raise AgError(
                    "Refusing to enter credentials outside the configured Keycloak login origin."
                )

    def submit(self, username: str, password: str) -> None:
        user = self.page.get_by_role(
            "textbox",
            name=re.compile(r"^(Username|Username or email|Email|Email address)\s*\*?$", re.I),
        )
        secret = self.page.get_by_label(re.compile(r"^\s*Password\s*\*?\s*$", re.I))
        submit = self.page.get_by_role(
            "button", name=re.compile(r"^(Sign in|Log in|Continue|Next)$", re.I)
        )
        # At most one identity-discovery screen followed by the company login form.
        for step in range(2):
            self.stage = "username field" if step == 0 else "company login form"
            user.wait_for(state="visible", timeout=self.remaining())
            self.check_target(user)
            user.fill(username, timeout=self.remaining())
            if secret.is_visible():
                self.stage = "password field"
                self.check_target(secret)
                secret.fill(password, timeout=self.remaining())
                self.check_target(secret)
                submit.click(timeout=self.remaining())
                return
            # Identity-first page (shared realm discovery by email domain): wait for the
            # browser to leave it before looking for the company realm's password form.
            self.stage = "email discovery"
            before = self.page.url
            submit.click(timeout=self.remaining())
            self.page.wait_for_url(lambda url, left=before: url != left, timeout=self.remaining())
            self.page.wait_for_load_state("domcontentloaded", timeout=self.remaining())
        raise AgError(
            "No supported password form; check company discovery and login prerequisites."
        )


def automatic_login(page: Any, api: Any, credentials: dict[str, str], *, timeout: int) -> None:
    form = KeycloakLoginPage(page, credentials["origin"], timeout_seconds=timeout)
    try:
        form.submit(credentials["username"], credentials["password"])
        form.stage = "return to the portal"
        wait_for_login(page, api, timeout_seconds=max(1, form.remaining() // 1000))
    except Exception as error:
        # Playwright errors contain locator values, including passwords passed to fill():
        # report only the step and the error type, or ag's own message.
        cause = str(error) if isinstance(error, AgError) else type(error).__name__
        raise AgError(
            f"Automatic Keycloak login failed at the {form.stage} step ({cause}). "
            "Check credentials, login origin, verified email and required actions; "
            "MFA/CAPTCHA need a separate login flow. Browser details omitted."
        ) from None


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


def browser_credentials(
    config: Mapping[str, Any], *, require_password: bool = True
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


def load_playwright() -> Any:
    """Optional runtime import shared by managed and ephemeral browser owners."""
    try:
        return importlib.import_module("playwright.sync_api")
    except ImportError:
        raise AgError(
            "Browser login needs: uv sync --extra ui and python -m playwright install chromium."
        ) from None


@dataclass(frozen=True)
class BrowserLogin:
    browser: Any
    context: Any
    page: Any
    api: TenantAPI


def launch_browser(
    runtime: Any,
    url: str,
    *,
    headless: bool,
    channel: str,
    insecure: bool,
    proxy: dict[str, str] | None = None,
) -> BrowserLogin:
    """Shared launch policy and partial-failure cleanup; lifetime belongs to caller."""
    options: dict[str, Any] = {"headless": headless}
    if channel == "chrome":
        options["channel"] = "chrome"
    if proxy:
        options["proxy"] = proxy
    browser = context = None
    try:
        browser = runtime.chromium.launch(**options)
        context = browser.new_context(**({"ignore_https_errors": True} if insecure else {}))
        page = context.new_page()
        return BrowserLogin(browser, context, page, TenantAPI(context.request, url, portal=True))
    except Exception as error:
        for resource in (context, browser):
            if resource is not None:
                try:
                    resource.close()
                except Exception:
                    pass
        raise browser_error(error, launching=True) from None


def sign_in(
    page: Any,
    api: TenantAPI,
    *,
    credentials: dict[str, str] | None,
    timeout: int,
) -> None:
    """One navigation and authentication flow, independent of browser ownership."""
    try:
        navigate_login(page, api.origin, credentials=credentials, timeout=timeout * 1000)
    except Exception as error:
        raise browser_error(error, launching=False) from None
    if credentials:
        automatic_login(page, api, credentials, timeout=timeout)
    else:
        print(
            "Log in through your company identity provider. Waiting for sign-in...", file=sys.stderr
        )
        wait_for_login(page, api, timeout_seconds=timeout)
