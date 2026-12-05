"""Offline identity binding, worker transport, privacy and lifecycle safeguards."""

import io
import json
import time
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ai_grid_e2e import browser_sessions, configuration, session_cli, tenant_auth
from ai_grid_e2e.browser_sessions import (
    BrowserOwner,
    BrowserResponse,
    BrowserSession,
    SessionSpec,
    managed_browser_session,
    open_worker,
    private_directory,
    read_private,
    receive,
    send,
    session_inventory,
    write_private,
)
from ai_grid_e2e.cli import parser
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.tenant import TenantAPI, TenantAuthenticationError

ORIGIN = "https://tenant.example.test"


@pytest.fixture
def config(monkeypatch, tmp_path):
    monkeypatch.setenv("AG_BROWSER_SESSION_DIR", str(tmp_path / "sessions"))
    return {
        "url": ORIGIN,
        "session": "acme-alice",
        "environment_scope": "test-environment",
        "insecure": False,
        "login_timeout": 2,
    }


@pytest.fixture
def owner(config):
    spec = SessionSpec.from_config(config)
    write_private(spec.metadata, spec.initial())
    result = BrowserOwner(spec.metadata)
    result.browser = Mock()
    result.browser.is_connected.return_value = True
    result.context = Mock()
    result.page = Mock()
    result.page.is_closed.return_value = False
    result.api = Mock(identity={"sub": "alice"}, origin=ORIGIN)
    result.api.authenticate.return_value = {"sub": "alice", "email": "alice@example.test"}
    return result


def acquire_request(owner, **options):
    return {
        **{key: owner.config[key] for key in ("scope", "session", "url", "insecure", "ca_file")},
        "interactive": False,
        **options,
    }


def test_scope_separates_environment_origin_and_profile(config):
    reference = SessionSpec.from_config(config)
    for change in (
        {"session": "beta-alice"},
        {"environment_scope": "other-environment"},
        {"url": "https://other.example.test"},
    ):
        assert SessionSpec.from_config({**config, **change}).identity != reference.identity
    assert len(str(reference.socket_path).encode()) < 108


@pytest.mark.parametrize("name", ["../alice", "/tmp/alice", "", "a" * 129])
def test_invalid_session_aliases_are_rejected(config, name):
    if not name:
        # None/empty programmatic selection resolves to the documented default identity.
        assert SessionSpec.from_config({**config, "session": name}).name == "default"
        return
    with pytest.raises(KeycloakError, match="Session name"):
        SessionSpec.from_config({**config, "session": name})


def test_metadata_is_private_and_contains_no_cookies_or_tokens(owner):
    owner.bind({"sub": "alice", "access_token": "do-not-save", "cookies": ["do-not-save"]})
    record = read_private(owner.metadata)
    assert record["subject"] == "alice"
    assert "do-not-save" not in owner.metadata.read_text()
    assert owner.metadata.stat().st_mode & 0o777 == 0o600
    assert owner.metadata.parent.stat().st_mode & 0o777 == 0o700


def test_wrong_user_never_rebinds_alias(owner):
    owner.bind({"sub": "alice"})
    browser, context = owner.browser, owner.context
    with pytest.raises(KeycloakError, match="identity binding"):
        owner.bind({"sub": "bob"})
    assert read_private(owner.metadata)["subject"] == "alice"
    browser.close.assert_called_once()
    context.close.assert_called_once()
    assert owner.context is None


def test_authenticated_session_is_reused_without_browser_login(owner):
    owner.bind({"sub": "alice"})
    assert owner.acquire(acquire_request(owner)) == {"subject": "alice", "reused": True}
    owner.page.goto.assert_not_called()
    owner.api.authenticate.assert_called_once()


@pytest.mark.parametrize(
    "change",
    [
        {"scope": "other-env"},
        {"session": "bob"},
        {"url": "https://other.test"},
        {"insecure": True},
        {"ca_file": "/other-ca.pem"},
    ],
)
def test_wrong_scope_or_tls_fails_before_identity_or_operations(owner, change):
    with pytest.raises(KeycloakError, match="does not match|TLS settings"):
        owner.acquire(acquire_request(owner, **change))
    owner.api.authenticate.assert_not_called()
    owner.context.request.fetch.assert_not_called()


def test_expired_session_never_prompts_unattended(owner):
    owner.api.authenticate.side_effect = TenantAuthenticationError("HTTP 401")
    with pytest.raises(TenantAuthenticationError, match="expired or closed"):
        owner.acquire(acquire_request(owner))
    owner.page.goto.assert_not_called()


def test_expired_session_can_login_again_as_same_user(owner, monkeypatch):
    owner.bind({"sub": "alice"})
    owner.api.authenticate.side_effect = TenantAuthenticationError("HTTP 401")
    completed = Mock()
    monkeypatch.setattr("ai_grid_e2e.browser_login.wait_for_login", completed)
    assert owner.acquire(acquire_request(owner, interactive=True))["reused"] is False
    completed.assert_called_once()
    assert read_private(owner.metadata)["subject"] == "alice"


def test_permission_failure_does_not_trigger_relogin(owner):
    owner.api.authenticate.side_effect = KeycloakError("HTTP 403")
    with pytest.raises(KeycloakError, match="403"):
        owner.acquire(acquire_request(owner, interactive=True))
    owner.page.goto.assert_not_called()


def test_closed_window_cannot_reuse_cookie_session(owner):
    owner.page.is_closed.return_value = True
    with pytest.raises(TenantAuthenticationError):
        owner.acquire(acquire_request(owner))
    assert owner.context is None


def test_manual_user_switch_blocks_write_before_backend_fetch(owner):
    owner.bind({"sub": "alice"})
    context = owner.context
    owner.api.authenticate.return_value = {"sub": "bob"}
    with pytest.raises(KeycloakError, match="identity binding"):
        owner.fetch(
            {
                "url": ORIGIN + "/maas-portal/maas/api/v1/api-keys",
                "method": "POST",
                "data": {"data": {"name": "qe-key"}},
            }
        )
    context.request.fetch.assert_not_called()


def test_cookie_request_is_verified_has_no_redirects_and_disposes_secret_response(owner):
    response = owner.context.request.fetch.return_value
    response.status = 201
    response.json.return_value = {"data": {"key": "one-time-secret", "id": "key-id"}}
    request = {
        "url": ORIGIN + "/maas-portal/maas/api/v1/api-keys",
        "method": "POST",
        "data": {"data": {"name": "qe-key"}},
    }
    result = owner.fetch(request)
    assert result["body"]["data"]["key"] == "one-time-secret"
    assert "one-time-secret" not in owner.metadata.read_text()
    owner.api.authenticate.assert_called_once()
    assert owner.context.request.fetch.call_args.kwargs["max_redirects"] == 0
    assert owner.context.request.fetch.call_args.kwargs["data"] == request["data"]
    response.dispose.assert_called_once()


@pytest.mark.parametrize("status", [200, 401, 403])
def test_long_lived_identity_checks_release_playwright_responses(status):
    request = Mock()
    response = request.fetch.return_value
    response.status = status
    response.json.return_value = {"data": {"sub": "alice"}}
    api = TenantAPI(request, ORIGIN, portal=True)
    if status == 200:
        assert api.authenticate()["sub"] == "alice"
    else:
        with pytest.raises(KeycloakError):
            api.authenticate()
    response.dispose.assert_called_once()


@pytest.mark.parametrize(
    "url",
    [
        "https://other.test/maas-portal/maas/api/v1/models",
        "http://tenant.example.test/maas-portal/maas/api/v1/models",
        "https://tenant.example.test:444/maas-portal/maas/api/v1/models",
        "https://user:password@tenant.example.test/maas-portal/maas/api/v1/models",
        ORIGIN + "/oauth2/callback",
        ORIGIN + "/maas-portal/maas/api/v1/models#fragment",
        ORIGIN + "/maas-portal/maas/api/v1/../../oauth2/callback",
        ORIGIN + "/maas-portal/maas/api/v1/%2e%2e/%2e%2e/oauth2/callback",
        ORIGIN + "/maas-portal/maas/api/v1/..%5coauth2",
    ],
)
def test_requests_cannot_leave_selected_api(owner, url):
    with pytest.raises(KeycloakError, match="outside"):
        owner.fetch({"url": url, "method": "GET"})
    owner.context.request.fetch.assert_not_called()


def test_browser_model_discovery_uses_same_read_only_endpoint_as_ui(owner):
    owner.context.request.fetch.return_value.status = 200
    owner.context.request.fetch.return_value.json.return_value = {"data": []}
    url = ORIGIN + "/maas-portal/gen-ai/api/v1/aaa/models?sources=maas"
    assert owner.fetch({"url": url, "method": "GET"})["status"] == 200
    assert owner.context.request.fetch.call_args.args[0] == url


@pytest.mark.parametrize(
    "suffix,method",
    [
        ("?sources=maas", "POST"),
        ("?sources=maas", "DELETE"),
        ("?sources=namespace", "GET"),
        ("?sources=maas,namespace", "GET"),
        ("?sources=maas&namespace=other", "GET"),
        ("", "GET"),
    ],
)
def test_genai_extension_does_not_allow_other_sources_or_writes(owner, suffix, method):
    with pytest.raises(KeycloakError, match="outside"):
        owner.fetch(
            {"url": ORIGIN + "/maas-portal/gen-ai/api/v1/aaa/models" + suffix, "method": method}
        )
    owner.context.request.fetch.assert_not_called()


USAGE_QUERY = (
    "/maas-portal/perses/api/proxy/projects/redhat-ods-monitoring/datasources/"
    "maas-portal-usage-logs-multi-tenancy/loki/api/v1/query"
)


@pytest.mark.parametrize("suffix", ["", "_range"])
def test_usage_reads_go_through_the_portal_perses_proxy(owner, suffix):
    owner.context.request.fetch.return_value.status = 200
    owner.context.request.fetch.return_value.json.return_value = {"status": "success"}
    url = ORIGIN + USAGE_QUERY + suffix + "?query=%7Bservice_name%3D%22x%22%7D"
    assert owner.fetch({"url": url, "method": "GET"})["status"] == 200


@pytest.mark.parametrize(
    "path,method",
    [
        (USAGE_QUERY, "POST"),
        (USAGE_QUERY.replace("/query", "/labels"), "GET"),
        ("/maas-portal/perses/api/api/v1/projects", "GET"),
        ("/maas-portal/perses/api/proxy/projects/p/datasources/d/prometheus/api/v1/query", "GET"),
        (USAGE_QUERY.replace("/maas-portal", ""), "GET"),
    ],
)
def test_usage_extension_allows_only_loki_reads(owner, path, method):
    with pytest.raises(KeycloakError, match="outside"):
        owner.fetch({"url": ORIGIN + path, "method": method})
    owner.context.request.fetch.assert_not_called()


def test_older_worker_reports_reload_without_closing_identity(monkeypatch):
    client = BrowserSession(Mock())
    monkeypatch.setattr(
        client,
        "call",
        Mock(
            side_effect=KeycloakError(
                "Browser request is outside the selected session's tenant API."
            )
        ),
    )
    with pytest.raises(KeycloakError, match="worker predates.*signed in again"):
        client.fetch(ORIGIN + "/maas-portal/gen-ai/api/v1/aaa/models?sources=maas", method="GET")
    client.connection.close.assert_not_called()


def test_response_and_wire_never_represent_invalid_json_as_success():
    with pytest.raises(ValueError):
        BrowserResponse(200, None, False).json()
    for value in (b"", b"bad\n", b"[]\n", b'{"ok":true}'):
        with pytest.raises(KeycloakError):
            receive(io.BytesIO(value))
    wire = io.BytesIO()
    send(wire, {"ok": True, "subject": "alice"})
    wire.seek(0)
    assert receive(wire) == {"ok": True, "subject": "alice"}


def test_private_metadata_and_directory_permissions_are_enforced(tmp_path):
    directory = tmp_path / "public"
    directory.mkdir(mode=0o755)
    with pytest.raises(KeycloakError, match="0700"):
        private_directory(directory)
    directory.chmod(0o700)
    path = directory / "session.json"
    path.write_text("{}")
    path.chmod(0o644)
    with pytest.raises(KeycloakError, match="0600"):
        read_private(path)
    path.chmod(0o600)
    linked = directory / "link"
    linked.symlink_to(path)
    with pytest.raises(KeycloakError):
        read_private(linked)


def test_client_connection_is_released_without_stopping_worker(config, monkeypatch, capsys):
    sock = Mock()
    monkeypatch.setattr(browser_sessions, "open_worker", lambda *args, **kwargs: sock)
    proxy = Mock()
    proxy.call.return_value = {"subject": "alice", "reused": True}
    monkeypatch.setattr(browser_sessions, "BrowserSession", lambda _: proxy)
    with managed_browser_session(config, interactive=False) as client:
        assert client is proxy
    proxy.close.assert_called_once()
    assert proxy.call.call_args.args[0] == "acquire"
    assert not capsys.readouterr().err


def test_stopped_session_cannot_start_without_interaction(config):
    with pytest.raises(KeycloakError, match='Session "acme-alice" is not signed in'):
        open_worker(SessionSpec.from_config(config), start=False)


def test_real_worker_protocol_status_and_shutdown_across_processes(config):
    # Runs the actual detached worker without launching Chromium or requiring UI deps.
    spec = SessionSpec.from_config(config)
    connection = open_worker(spec, start=True)
    connection.settimeout(5)
    client = BrowserSession(connection)
    try:
        assert client.call("status")["state"] == "closed"
        with pytest.raises(KeycloakError, match="verified session lease"):
            client.call("fetch", url=ORIGIN + "/maas-portal/maas/api/v1/models", method="GET")
        assert client.call("stop")["state"] == "closed"
    finally:
        client.close()
    deadline = time.monotonic() + 5
    while spec.socket_path.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not spec.socket_path.exists()
    assert read_private(spec.metadata)["session"] == "acme-alice"


def test_named_session_flags_share_the_tenant_connection_options(tmp_path):
    for command in (["get", "models"], ["get", "subscriptions"], ["create", "api-key", "qe-key"]):
        args = parser().parse_args([*command, "--session", "acme-alice", "--tenant-url", ORIGIN])
        args.environment = tmp_path / "missing"
        args.environment.write_text(
            "apiVersion: ai-grid.io/v1alpha1\nkind: Config\ncurrent-context: test\n"
            "contexts: [{name: test, context: {clusters: [hub]}}]\n"
        )
        assert tenant_auth.settings(args)["session"] == "acme-alice"
        args.user_token_env = "OTHER_IDENTITY_TOKEN"
        with pytest.raises(KeycloakError, match="not both"):
            tenant_auth.settings(args)


def test_session_management_commands_are_registered():
    for command in (["login"], ["logout"], ["get", "sessions"], ["list", "sessions"]):
        assert parser().parse_args(command).kind == "session"


def test_shared_connection_uses_selected_managed_identity(config, monkeypatch):
    request = Mock()
    request.fetch.return_value = BrowserResponse(200, {"data": {"sub": "alice"}})
    leases = []

    @contextmanager
    def managed(selected, *, interactive, sign_in):
        leases.append((selected["session"], interactive))
        yield request

    monkeypatch.setattr(browser_sessions, "managed_browser_session", managed)
    for alias in ("acme-alice", "acme-bob", "acme-alice"):
        with tenant_auth.user_connection({**config, "session": alias}, interactive=False) as api:
            assert api.portal and api.identity == {"sub": "alice"}
    assert leases == [("acme-alice", False), ("acme-bob", False), ("acme-alice", False)]


def test_missing_token_fallback_never_uses_cached_identity(config, monkeypatch):
    monkeypatch.delenv("QE_MISSING_USER_TOKEN", raising=False)
    managed = Mock(side_effect=AssertionError("Must not borrow cached identity"))
    monkeypatch.setattr(browser_sessions, "managed_browser_session", managed)
    loader = Mock(side_effect=ImportError)
    monkeypatch.setattr("ai_grid_e2e.browser_login.importlib.import_module", loader)
    with pytest.raises(KeycloakError, match="Browser login needs"):
        with tenant_auth.user_connection(
            {**config, "user_token_env": "QE_MISSING_USER_TOKEN"}, interactive=True, sign_in=True
        ):
            pytest.fail("No browser runtime")
    managed.assert_not_called()


def test_explicit_session_overrides_configured_token_reference(tmp_path, monkeypatch):
    monkeypatch.setattr(
        configuration.Environment,
        "load",
        lambda *args: configuration.Environment(
            [],
            tenant={"url": ORIGIN, "user_token_env": "OTHER_USER_TOKEN"},
            selected_context="resolved-environment",
        ),
    )
    path = tmp_path / "environment.yaml"
    path.touch()
    args = parser().parse_args(["login", "--session", "alice", "--environment", str(path)])
    args = invocation(args)
    result = tenant_auth.settings(args)
    assert "user_token_env" not in result
    assert args.environment_context == "resolved-environment"
    assert "resolved-environment" in result["environment_scope"]


def test_session_list_never_authenticates_or_launches_browser(config, monkeypatch, capsys):
    monkeypatch.setattr(session_cli, "settings", lambda _: config)
    monkeypatch.setattr(
        session_cli, "user_connection", Mock(side_effect=AssertionError("Must not authenticate"))
    )
    inventory = Mock(return_value=[{"session": "acme-alice", "state": "closed", "subject": "a"}])
    monkeypatch.setattr(session_cli, "session_inventory", inventory)
    session_cli.session_command(parser().parse_args(["get", "sessions", "--output", "json"]))
    assert json.loads(capsys.readouterr().out)[0]["session"] == "acme-alice"
    assert inventory.call_args.kwargs == {"all_sessions": True}


def test_session_list_without_session_lists_all_after_real_settings(monkeypatch, tmp_path, capsys):
    # Real settings() fills in the default session name; listing must still cover all.
    monkeypatch.setattr(
        configuration.Environment,
        "load",
        lambda *args: configuration.Environment([], tenant={"url": ORIGIN}, selected_context="ctx"),
    )
    path = tmp_path / "environment.yaml"
    path.touch()
    inventory = Mock(return_value=[])
    monkeypatch.setattr(session_cli, "session_inventory", inventory)
    session_cli.session_command(
        parser().parse_args(["get", "sessions", "--environment", str(path)])
    )
    assert inventory.call_args.kwargs == {"all_sessions": True}
    session_cli.session_command(
        parser().parse_args(["get", "sessions", "--session", "x", "--environment", str(path)])
    )
    assert inventory.call_args.kwargs == {"all_sessions": False}


def test_login_and_logout_cli_use_shared_session(config, monkeypatch, capsys):
    monkeypatch.setattr(session_cli, "settings", lambda _: config)

    @contextmanager
    def connect(selected, *, interactive, sign_in):
        assert selected["session"] == "acme-alice" and not interactive and sign_in
        yield SimpleNamespace(identity={"sub": "alice"})

    monkeypatch.setattr(session_cli, "user_connection", connect)
    session_cli.session_command(parser().parse_args(["login", "--output", "json"]))
    assert json.loads(capsys.readouterr().out)["subject"] == "alice"
    inventory = Mock(return_value=[])
    monkeypatch.setattr(session_cli, "session_inventory", inventory)
    session_cli.session_command(parser().parse_args(["logout", "--all"]))
    assert inventory.call_args.kwargs == {"stop": True, "all_sessions": True}
    with pytest.raises(KeycloakError, match="not both"):
        session_cli.session_command(parser().parse_args(["logout", "--all", "--session", "alice"]))


def test_busy_worker_listing_reports_unavailable_but_logout_must_be_confirmed(
    owner, config, monkeypatch
):
    client = Mock()
    client.call.side_effect = KeycloakError("Browser worker connection failed")
    monkeypatch.setattr(browser_sessions, "_connect", lambda _: Mock())
    monkeypatch.setattr(browser_sessions, "BrowserSession", lambda _: client)
    assert session_inventory(config)[0]["state"] == "busy-or-unavailable"
    with pytest.raises(KeycloakError, match="Could not confirm browser logout"):
        session_inventory(config, stop=True)
    assert client.close.call_count == 2


def test_automatic_headless_login_binds_selector_and_keeps_password_out_of_metadata(
    owner, monkeypatch
):
    from ai_grid_e2e import browser_login

    old_browser = owner.browser
    new_browser, new_context, new_page = Mock(), Mock(), Mock()
    api = Mock(identity={"sub": "alice"}, origin=ORIGIN)

    def launch():
        owner.browser, owner.context, owner.page, owner.api = (
            new_browser,
            new_context,
            new_page,
            api,
        )

    monkeypatch.setattr(owner, "launch", launch)
    login = Mock()
    monkeypatch.setattr(browser_login, "automatic_login", login)
    credentials = {
        "username": "alice",
        "password": "never-save-password",
        "origin": ORIGIN,
        "idp": "company",
    }
    result = owner.acquire(
        acquire_request(owner, credentials=credentials, browser="chrome", headless=True)
    )
    assert result == {"subject": "alice", "reused": False}
    old_browser.close.assert_called_once()
    assert owner.config["headless"] is True and owner.config["browser"] == "chrome"
    assert read_private(owner.metadata)["login_selector"] == ["alice", ORIGIN, "company"]
    assert "never-save-password" not in owner.metadata.read_text()
    login.assert_called_once()


def test_automatic_login_cannot_borrow_session_for_another_username(owner):
    owner.bind({"sub": "alice"})
    owner.config["login_selector"] = ["alice", ORIGIN, "company"]
    with pytest.raises(KeycloakError, match="another login identity"):
        owner.acquire(
            acquire_request(
                owner,
                credentials={
                    "username": "bob",
                    "password": "secret",
                    "origin": ORIGIN,
                    "idp": "company",
                },
            )
        )
    owner.api.authenticate.assert_not_called()


def test_automatic_login_reuses_matching_subject_without_form_or_browser(owner):
    owner.bind({"sub": "alice"})
    owner.config["login_selector"] = ["alice", ORIGIN, "company"]
    assert (
        owner.acquire(
            acquire_request(
                owner,
                credentials={
                    "username": "alice",
                    "password": "secret",
                    "origin": ORIGIN,
                    "idp": "company",
                },
            )
        )["reused"]
        is True
    )
    owner.page.goto.assert_not_called()


def test_failed_automatic_login_closes_browser_without_resource_request(owner, monkeypatch):
    from ai_grid_e2e import browser_login

    def launch():
        owner.context, owner.page, owner.browser = Mock(), Mock(), Mock()
        owner.api = Mock(identity={"sub": "alice"}, origin=ORIGIN)

    monkeypatch.setattr(owner, "launch", launch)
    monkeypatch.setattr(
        browser_login, "automatic_login", Mock(side_effect=KeycloakError("Automatic login failed"))
    )
    with pytest.raises(KeycloakError, match="Automatic login failed"):
        owner.acquire(
            acquire_request(
                owner, credentials={"username": "alice", "password": "secret", "origin": ORIGIN}
            )
        )
    assert owner.context is None and owner.browser is None


def test_matching_live_login_can_be_reused_without_password(owner):
    owner.bind({"sub": "alice"})
    owner.config["login_selector"] = ["alice", ORIGIN, "company"]
    request = acquire_request(
        owner, credentials={"username": "alice", "password": "", "origin": ORIGIN, "idp": "company"}
    )
    assert owner.acquire(request)["reused"] is True
    owner.api.authenticate.side_effect = TenantAuthenticationError("expired")
    with pytest.raises(KeycloakError, match="password environment variable"):
        owner.acquire(request)
    owner.page.goto.assert_not_called()


def test_automatic_client_refuses_old_worker_without_identity_protocol(config, monkeypatch):
    monkeypatch.setenv("QE_LOGIN_PASSWORD", "secret")
    proxy = Mock()
    proxy.call.return_value = {"subject": "other-user", "reused": True}
    monkeypatch.setattr(browser_sessions, "open_worker", lambda *args, **kwargs: Mock())
    monkeypatch.setattr(browser_sessions, "BrowserSession", lambda _: proxy)
    config = {
        **config,
        "username": "alice",
        "password_env": "QE_LOGIN_PASSWORD",
        "login_origin": ORIGIN,
    }
    with pytest.raises(KeycloakError, match="predates automatic login"):
        with managed_browser_session(config, interactive=False):
            pytest.fail("Old worker must not expose another user's authenticated connection")
    proxy.close.assert_called_once()


class _Pipe:
    """A socket stand-in whose stream answers each request with ok."""

    def __init__(self, broken_close=False):
        self.sent = []
        self.broken_close = broken_close
        self.closed = False

    def makefile(self, _mode):
        pipe = self

        class Stream(io.BytesIO):
            def write(self, data):
                pipe.sent.append(json.loads(data))
                return len(data)

            def flush(self):
                pass

            def readline(self, _limit=-1):
                return b'{"ok": true, "status": 200}\n'

            def close(self):
                if pipe.broken_close:
                    pipe.broken_close = False  # Only the first close fails, as for a socket.
                    raise BrokenPipeError(32, "Broken pipe")

        return Stream()

    def close(self):
        self.closed = True


def test_idle_session_renews_its_lease_before_sending(monkeypatch):
    session = browser_sessions.BrowserSession(_Pipe())
    order = []
    session.renew = lambda: order.append("renew")
    session.call("fetch", url="u", method="GET")
    assert order == []  # Recently used: no renewal.
    session.last_used = time.monotonic() - browser_sessions.LEASE_RENEW_SECONDS - 1
    session.call("fetch", url="u", method="POST")
    assert order == ["renew"]


def test_acquire_never_triggers_renewal():
    session = browser_sessions.BrowserSession(_Pipe())
    session.renew = Mock(side_effect=AssertionError("acquire must not renew"))
    session.last_used = 0
    session.call("acquire")


def test_closing_a_connection_the_worker_ended_does_not_raise():
    pipe = _Pipe(broken_close=True)
    browser_sessions.BrowserSession(pipe).close()
    assert pipe.closed


def run_session(monkeypatch, config, inventory, *argv):
    monkeypatch.setattr(session_cli, "settings", lambda _: dict(config))
    monkeypatch.setattr(session_cli, "session_inventory", Mock(side_effect=inventory))
    session_cli.session_command(parser().parse_args(list(argv)))


def test_logout_reports_change_results_and_missing_session_is_not_found(
    config, monkeypatch, capsys
):
    closed = [{"session": "acme-alice", "subject": "a", "state": "closed", "stopped": True}]
    run_session(monkeypatch, config, [closed], "logout", "-o", "json")
    result = json.loads(capsys.readouterr().out)
    assert {k: result[k] for k in ("kind", "name", "result", "changed")} == {
        "kind": "session",
        "name": "acme-alice",
        "result": "logged-out",
        "changed": True,
    }
    with pytest.raises(KeycloakError, match='session "acme-alice" not found'):
        run_session(monkeypatch, config, [[]], "logout")
    run_session(monkeypatch, config, [[]], "logout", "--ignore-not-found")
    run_session(monkeypatch, config, [[]], "logout", "--all")
    captured = capsys.readouterr()
    assert captured.out == "" and "No resources found." in captured.err


def test_login_reports_signed_in_then_unchanged(config, monkeypatch, capsys):
    @contextmanager
    def connection(*args, **kwargs):
        yield SimpleNamespace(identity={"sub": "alice"})

    monkeypatch.setattr(session_cli, "user_connection", connection)
    run_session(monkeypatch, config, [[]], "login")
    signed_in = [{"session": "acme-alice", "state": "authenticated"}]
    run_session(monkeypatch, config, [signed_in], "login")
    assert capsys.readouterr().out.splitlines() == [
        "session/acme-alice signed-in",
        "session/acme-alice unchanged",
    ]


def test_session_list_text_is_sorted_by_name(config, monkeypatch, capsys):
    items = [{"session": name, "state": "closed"} for name in ("zed", "amy")]
    run_session(monkeypatch, config, [items], "list", "sessions", "-o", "name")
    assert capsys.readouterr().out.splitlines() == ["session/amy", "session/zed"]


@pytest.mark.parametrize(("state", "stopped"), [("closed", True), ("authenticated", False)])
def test_failed_acquire_stops_only_a_worker_without_a_signed_in_user(
    config, monkeypatch, state, stopped
):
    monkeypatch.setattr(browser_sessions, "open_worker", lambda *args, **kwargs: Mock())
    proxy = Mock()

    def call(operation, **_):
        if operation == "acquire":
            raise KeycloakError("Chromium does not trust the login endpoint")
        return {"state": state}

    proxy.call.side_effect = call
    monkeypatch.setattr(browser_sessions, "BrowserSession", lambda _: proxy)
    with pytest.raises(KeycloakError, match="does not trust"):
        with managed_browser_session(config, interactive=False):
            pytest.fail("Must not yield")
    operations = [c.args[0] for c in proxy.call.call_args_list]
    assert ("stop" in operations) is stopped
    proxy.close.assert_called_once()


def test_login_replaces_a_session_with_other_tls_settings(config, monkeypatch):
    spec = SessionSpec.from_config(config)
    private_directory(spec.root)
    write_private(spec.metadata, spec.initial())
    inventory = Mock(return_value=[{"session": "acme-alice", "stopped": True}])
    monkeypatch.setattr(browser_sessions, "session_inventory", inventory)
    assert not browser_sessions.replace_changed_session(config)
    inventory.assert_not_called()
    assert browser_sessions.replace_changed_session({**config, "insecure": True})
    assert inventory.call_args.kwargs == {"stop": True}


@pytest.mark.parametrize(("flags", "shown"), [((), False), (("-v",), True)])
def test_login_reports_a_replaced_session_only_when_verbose(
    config, monkeypatch, capsys, flags, shown
):
    @contextmanager
    def connection(*args, **kwargs):
        yield SimpleNamespace(identity={"sub": "alice"})

    monkeypatch.setattr(session_cli, "user_connection", connection)
    monkeypatch.setattr(session_cli, "replace_changed_session", lambda _: True)
    run_session(monkeypatch, config, [[]], "login", *flags)
    captured = capsys.readouterr()
    assert captured.out == "session/acme-alice signed-in\n"
    assert ("Logged out session acme-alice" in captured.err) is shown


def test_resource_commands_reuse_only_a_signed_in_session(config, monkeypatch):
    monkeypatch.setenv("QE_LOGIN_PASSWORD", "secret")
    automatic = {
        **config,
        "username": "alice",
        "password_env": "QE_LOGIN_PASSWORD",
        "login_origin": ORIGIN,
    }
    # Configured credentials never start a worker for a resource command.
    with pytest.raises(KeycloakError, match='Session "acme-alice" is not signed in'):
        with tenant_auth.user_connection(automatic, interactive=True):
            pytest.fail("Must not sign in")
    assert not SessionSpec.from_config(config).socket_path.exists()
    # A running but expired session is reported the same way, without a login.
    proxy = Mock()

    def call(operation, **arguments):
        if operation == "acquire":
            assert not arguments["interactive"] and arguments["credentials"] is None
            raise TenantAuthenticationError("Browser session expired or closed.")
        return {"state": "expired"}

    proxy.call.side_effect = call
    monkeypatch.setattr(browser_sessions, "open_worker", lambda *args, **kwargs: Mock())
    monkeypatch.setattr(browser_sessions, "BrowserSession", lambda _: proxy)
    with pytest.raises(KeycloakError, match="not signed in"):
        with managed_browser_session(automatic, interactive=True, sign_in=False):
            pytest.fail("Must not yield")
