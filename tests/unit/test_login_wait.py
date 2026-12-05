"""Shared browser-login completion checks; no live product login is exercised."""

from unittest.mock import Mock

import pytest

from ai_grid_e2e.cli import parser
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.tenant import TenantAuthenticationError
from ai_grid_e2e.tenant_auth import settings, wait_for_login

ORIGIN = "https://tenant.example.test"


def client():
    api = Mock(origin=ORIGIN, identity={"sub": "company-user"})
    return api


def test_navigation_event_is_followed_by_verified_identity(capsys):
    page, api = Mock(), client()
    order = []
    page.wait_for_url.side_effect = lambda *args, **kwargs: order.append("portal_navigation")
    api.authenticate.side_effect = lambda: order.append("verified_identity")
    wait_for_login(page, api, timeout_seconds=40)
    assert order == ["portal_navigation", "verified_identity"]
    assert page.wait_for_url.call_args.kwargs == {
        "timeout": 40000,
        "wait_until": "domcontentloaded",
    }
    assert "Sign-in detected." in capsys.readouterr().err


@pytest.mark.parametrize(
    "url, expected",
    [
        (ORIGIN + "/maas-portal/", True),
        (ORIGIN + "/maas-portal/models?state=not-logged", True),
        (ORIGIN + "/maas-portal", True),
        (ORIGIN + "/oauth2/callback", False),
        (ORIGIN + "/maas-portal-unauthenticated/", False),
        (ORIGIN + "/realms/saas/protocol/openid-connect/auth", False),
        ("https://other.example.test/maas-portal/", False),
        ("http://tenant.example.test/maas-portal/", False),
        ("https://tenant.example.test:8443/maas-portal/", False),
        ("https://tenant.example.test:443/maas-portal/", True),
    ],
)
def test_portal_completion_requires_exact_origin_and_path(url, expected):
    page = Mock()
    wait_for_login(page, client())
    predicate = page.wait_for_url.call_args.args[0]
    assert predicate(url) is expected


def test_portal_url_alone_is_not_success(capsys):
    api = client()
    api.authenticate.side_effect = TenantAuthenticationError("HTTP 401")
    with pytest.raises(TenantAuthenticationError):
        wait_for_login(Mock(), api)
    assert "Sign-in detected." not in capsys.readouterr().err


def test_login_timeout_is_sanitized_and_does_not_start_operations(capsys):
    page, api = Mock(), client()
    page.wait_for_url.side_effect = TimeoutError("https://sso.test/?code=private-oauth-code")
    with pytest.raises(KeycloakError, match="Timed out") as error:
        wait_for_login(page, api, timeout_seconds=1)
    assert "private-oauth-code" not in str(error.value)
    api.authenticate.assert_not_called()
    assert "Sign-in detected." not in capsys.readouterr().err


def test_browser_close_is_sanitized():
    page, api = Mock(), client()
    page.wait_for_url.side_effect = RuntimeError("Target closed at https://sso.test/?code=secret")
    with pytest.raises(KeycloakError, match="interrupted") as error:
        wait_for_login(page, api)
    assert "secret" not in str(error.value)
    api.authenticate.assert_not_called()


@pytest.mark.parametrize("value", [0, -1, "forever"])
def test_invalid_timeout_never_waits(value):
    page, api = Mock(), client()
    with pytest.raises(KeycloakError, match="positive"):
        wait_for_login(page, api, timeout_seconds=value)
    page.wait_for_url.assert_not_called()


def test_login_timeout_belongs_to_login_only(tmp_path):
    for command in (["get", "models"], ["create", "api-key", "qe-key"]):
        with pytest.raises(SystemExit):
            parser().parse_args([*command, "--login-timeout", "60"])
    args = parser().parse_args(["login", "--tenant-url", ORIGIN, "--login-timeout", "60"])
    args.environment = tmp_path / "missing"
    args.environment.write_text(
        "apiVersion: ai-grid.io/v1alpha1\nkind: Config\ncurrent-context: test\n"
        "contexts: [{name: test, context: {clusters: [hub]}}]\n"
    )
    assert settings(args)["login_timeout"] == 60
    args.login_timeout = 0
    with pytest.raises(KeycloakError, match="positive"):
        settings(args)
