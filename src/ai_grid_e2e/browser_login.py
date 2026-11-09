"""Controlled Keycloak form login shared by headed and headless browser connections."""

import re
import time
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ai_grid_e2e.cluster_discovery import base_url
from ai_grid_e2e.errors import AgError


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
        secret = self.page.get_by_label(re.compile(r"^Password\s*\*?$", re.I))
        submit = self.page.get_by_role(
            "button", name=re.compile(r"^(Sign in|Log in|Continue|Next)$", re.I)
        )
        # At most one identity-discovery screen followed by the company login form.
        for _ in range(2):
            user.wait_for(state="visible", timeout=self.remaining())
            self.check_target(user)
            user.fill(username, timeout=self.remaining())
            if secret.is_visible():
                self.check_target(secret)
                secret.fill(password, timeout=self.remaining())
                self.check_target(secret)
                submit.click(timeout=self.remaining())
                return
            submit.click(timeout=self.remaining())
        raise AgError(
            "No supported password form; check company discovery and login prerequisites."
        )


def automatic_login(page: Any, api: Any, credentials: dict[str, str], *, timeout: int) -> None:
    from ai_grid_e2e.tenant_connection import wait_for_login

    try:
        form = KeycloakLoginPage(page, credentials["origin"], timeout_seconds=timeout)
        form.submit(credentials["username"], credentials["password"])
        wait_for_login(page, api, timeout_seconds=max(1, form.remaining() // 1000))
    except Exception:
        # Playwright errors contain locator values, including passwords passed to fill().
        raise AgError(
            "Automatic Keycloak login failed. Check credentials, login origin/company IdP, "
            "verified email and required actions; MFA/CAPTCHA need a separate login flow. "
            "Browser details omitted."
        ) from None
