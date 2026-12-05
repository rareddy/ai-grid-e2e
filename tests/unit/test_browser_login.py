"""Offline login safeguards supporting T-UI-01/RHAI-19931 (P0, U-T-A1, Auto).

These checks do not establish live company federation or product acceptance.
"""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ai_grid_e2e import tenant_auth
from ai_grid_e2e.audit import safe_argv
from ai_grid_e2e.browser_login import KeycloakLoginPage, automatic_login, navigate_login
from ai_grid_e2e.cli import parser
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.keycloak.transport import KeycloakError

LOGIN = "https://keycloak.example.test"
TENANT = "https://tenant.example.test"
SECRET = "local-test-only-password"


@pytest.fixture
def login_page():
    page, user, password, submit = Mock(), Mock(), Mock(), Mock()
    page.url = LOGIN + "/realms/saas/protocol/openid-connect/auth"
    user.evaluate.return_value = LOGIN + "/realms/saas/login-actions/authenticate"
    password.evaluate.return_value = user.evaluate.return_value
    page.get_by_role.side_effect = lambda role, **kwargs: user if role == "textbox" else submit
    page.get_by_label.return_value = password
    password.is_visible.return_value = True
    return page, user, password, submit


def test_standard_keycloak_form(login_page):
    page, user, password, submit = login_page
    KeycloakLoginPage(page, LOGIN, timeout_seconds=2).submit("alice", SECRET)
    user.fill.assert_called_once()
    assert user.fill.call_args.args == ("alice",)
    assert password.fill.call_args.args == (SECRET,)
    submit.click.assert_called_once()


def test_identity_first_then_company_password_form(login_page):
    page, user, password, submit = login_page
    password.is_visible.side_effect = [False, True]
    KeycloakLoginPage(page, LOGIN, timeout_seconds=2).submit("alice@company.test", SECRET)
    assert user.fill.call_count == 2
    password.fill.assert_called_once()
    assert submit.click.call_count == 2
    # The company realm's form is looked up only after leaving the discovery page.
    page.wait_for_url.assert_called_once()


def test_password_label_matches_keycloak_whitespace_wrapped_label(login_page):
    page, *_ = login_page
    KeycloakLoginPage(page, LOGIN, timeout_seconds=2).submit("alice", SECRET)
    pattern = page.get_by_label.call_args.args[0]
    # Keycloak 26's v2 theme renders the label text inside newlines and indentation.
    assert pattern.search("\n        \n            Password\n        \n        ")
    assert pattern.search("Password *")
    assert not pattern.search("Show password")


@pytest.mark.parametrize("target", ["page", "action", "http", "path"])
def test_credentials_are_never_entered_on_untrusted_page_or_form(login_page, target):
    page, user, password, submit = login_page
    if target == "page":
        page.url = "https://accounts.google.com/login"
    elif target == "action":
        user.evaluate.return_value = "https://other.example.test/realms/x/login"
    elif target == "http":
        page.url = LOGIN.replace("https:", "http:") + "/realms/saas/login"
    else:
        page.url = LOGIN + "/unrelated-login"
    with pytest.raises(KeycloakError, match="Refusing to enter credentials"):
        KeycloakLoginPage(page, LOGIN, timeout_seconds=2).submit("alice", SECRET)
    user.fill.assert_not_called()
    password.fill.assert_not_called()
    submit.click.assert_not_called()


def test_missing_password_form_is_bounded(login_page):
    page, _, password, submit = login_page
    password.is_visible.return_value = False
    with pytest.raises(KeycloakError, match="No supported password form"):
        KeycloakLoginPage(page, LOGIN, timeout_seconds=2).submit("alice", SECRET)
    password.fill.assert_not_called()
    assert submit.click.call_count == 2


def test_password_bearing_playwright_error_is_sanitized(login_page):
    page, _, password, _ = login_page
    password.fill.side_effect = RuntimeError("fill(" + SECRET + ") https://oauth.test?code=secret")
    with pytest.raises(KeycloakError) as error:
        automatic_login(
            page, Mock(), {"origin": LOGIN, "username": "alice", "password": SECRET}, timeout=2
        )
    assert SECRET not in str(error.value) and "oauth.test" not in str(error.value)
    assert "required actions" in str(error.value)


def test_success_still_requires_backend_identity_verification(login_page, monkeypatch):
    page, _, _, _ = login_page
    verify = Mock(side_effect=KeycloakError("The tenant endpoint did not verify an identity"))
    monkeypatch.setattr("ai_grid_e2e.browser_login.wait_for_login", verify)
    with pytest.raises(KeycloakError, match="Automatic Keycloak login failed"):
        automatic_login(
            page, Mock(), {"origin": LOGIN, "username": "alice", "password": SECRET}, timeout=2
        )
    verify.assert_called_once()


def test_idp_hint_changes_only_trusted_keycloak_authorization_requests():
    page = Mock()
    credentials = {"origin": LOGIN, "username": "alice", "password": SECRET, "idp": "qe-company"}
    navigate_login(page, TENANT, credentials=credentials, timeout=2000)
    handler = page.route.call_args.args[1]
    for origin in (LOGIN, "https://other.test"):
        route = Mock(
            request=SimpleNamespace(
                url=origin + "/realms/saas/protocol/openid-connect/auth?client_id=portal"
            )
        )
        handler(route)
        if origin == LOGIN:
            rewritten = route.continue_.call_args.kwargs["url"]
            assert "kc_idp_hint=qe-company" in rewritten
            assert SECRET not in rewritten and "alice" not in rewritten
        else:
            route.continue_.assert_called_once_with()
    page.unroute.assert_called_once_with("**/*", handler)


def arguments(tmp_path, *flags):
    args = parser().parse_args(["login", "--tenant-url", TENANT, *flags])
    args.environment = tmp_path / "missing.yaml"
    args.environment.write_text(
        "apiVersion: ai-grid.io/v1alpha1\nkind: Config\ncurrent-context: test\n"
        "contexts: [{name: test, context: {clusters: [hub]}}]\n"
    )
    return args


@pytest.mark.parametrize(
    "flags",
    [
        ["--username", "alice"],
        ["--password-env", "QE_USER_PASSWORD"],
        ["--username", "alice", "--password-env", "QE_USER_PASSWORD"],
        ["--login-idp", "company"],
    ],
)
def test_incomplete_automatic_inputs_fail_before_browser(tmp_path, flags):
    with pytest.raises(KeycloakError):
        tenant_auth.settings(arguments(tmp_path, *flags))


def test_automatic_configuration_has_only_password_reference(tmp_path, monkeypatch):
    monkeypatch.setenv("QE_USER_PASSWORD", SECRET)
    flags = [
        "--username",
        "alice",
        "--password-env",
        "QE_USER_PASSWORD",
        "--login-origin",
        LOGIN,
    ]
    args = arguments(tmp_path, *flags)
    args = invocation(args)
    config = tenant_auth.settings(args)
    assert config["username"] == "alice" and config["login_origin"] == LOGIN
    assert SECRET not in repr(config)
    assert tenant_auth.browser_credentials(config)["password"] == SECRET
    replay = args.replay_flags("tenant")
    assert "--password-env" in replay and SECRET not in repr(safe_argv(replay))
    monkeypatch.delenv("QE_USER_PASSWORD")
    with pytest.raises(KeycloakError, match="password environment variable"):
        tenant_auth.browser_credentials(config)


def test_token_and_password_are_mutually_exclusive(tmp_path):
    with pytest.raises(KeycloakError, match="not both"):
        tenant_auth.settings(
            arguments(
                tmp_path,
                "--username",
                "alice",
                "--password-env",
                "QE_USER_PASSWORD",
                "--user-token-env",
                "OTHER_TOKEN",
            )
        )


def configured_arguments(tmp_path, command, tenant):
    import yaml

    path = tmp_path / "environment.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "apiVersion": "ai-grid.io/v1alpha1",
                "kind": "Config",
                "current-context": "local",
                "contexts": [
                    {
                        "name": "local",
                        "context": {"clusters": ["unused-kube-context"], "tenant": tenant},
                    }
                ],
            }
        )
    )
    return parser().parse_args([*command, "--environment", str(path)])


@pytest.mark.parametrize(
    "command,username",
    [
        (["login", "--session", "acme-alice"], "alice@acme.test"),
        (["get", "models", "--session", "beta-bob"], "bob@beta.test"),
        (["get", "subscriptions", "--session", "acme-alice"], "alice@acme.test"),
        (["create", "api-key", "qe-key", "--session", "acme-alice"], "alice@acme.test"),
    ],
)
def test_named_config_identity_is_shared_across_tenant_commands(tmp_path, command, username):
    args = configured_arguments(
        tmp_path,
        command,
        {
            "url": TENANT,
            "login-origin": LOGIN,
            "identities": {
                "acme-alice": {
                    "username": "alice@acme.test",
                    "password-env": "ALICE_SECRET",
                    "login-idp": "qe-acme",
                },
                "beta-bob": {"username": "bob@beta.test", "password-env": "BOB_SECRET"},
            },
        },
    )
    args = invocation(args)
    selected = tenant_auth.settings(args)
    assert "identities" not in selected
    if command[0] == "login":
        assert selected["username"] == username and selected["login_origin"] == LOGIN
        assert "--password-env" in args.replay_flags("tenant")
    else:  # Other tenant commands reuse the signed-in session and never sign in.
        assert "username" not in selected
        assert "--password-env" not in args.replay_flags("tenant")


@pytest.mark.parametrize("command", [["logout", "--all"], ["get", "sessions"]])
def test_session_management_does_not_need_configured_users_password(tmp_path, command):
    args = configured_arguments(
        tmp_path,
        command,
        {
            "url": TENANT,
            "identities": {
                "default": {"username": "alice", "password-env": "NO_PASSWORD_AVAILABLE"}
            },
        },
    )
    assert "username" not in tenant_auth.settings(args)


def test_config_rejects_literal_passwords(tmp_path):
    args = configured_arguments(
        tmp_path,
        ["login"],
        {
            "url": TENANT,
            "login-origin": LOGIN,
            "identities": {"default": {"username": "alice", "password": SECRET}},
        },
    )
    with pytest.raises(KeycloakError, match="Never store a password value") as error:
        tenant_auth.settings(args)
    assert SECRET not in str(error.value)


def test_no_interactive_flag_means_no_prompts_for_any_tenant_command(tmp_path, monkeypatch):
    forbidden = Mock(side_effect=AssertionError("Automated commands must not prompt"))
    monkeypatch.setattr("builtins.input", forbidden)

    monkeypatch.setattr("getpass.getpass", forbidden)
    for command in (
        ["login"],
        ["get", "models"],
        ["get", "subscriptions"],
        ["create", "api-key", "qe-key"],
    ):
        args = configured_arguments(
            tmp_path,
            command,
            {
                "url": TENANT,
                "login-origin": LOGIN,
                "identities": {"default": {"username": "alice", "password-env": "QE_PASSWORD"}},
            },
        )
        assert args.interactive is False
        selected = tenant_auth.settings(args)
        assert selected.get("username") == ("alice" if command == ["login"] else None)
    forbidden.assert_not_called()


@pytest.mark.parametrize("flag", ["-i", "--interactive"])
def test_interactive_can_accept_configured_login_defaults(tmp_path, monkeypatch, capsys, flag):

    args = configured_arguments(
        tmp_path,
        ["login", "--session", "alice", flag],
        {
            "url": TENANT,
            "login-origin": LOGIN,
            "identities": {
                "alice": {"username": "alice@company.test", "password-env": "QE_PASSWORD"}
            },
        },
    )
    monkeypatch.setenv("QE_PASSWORD", SECRET)
    confirm = Mock(side_effect=["", "password"])
    monkeypatch.setattr("builtins.input", confirm)
    hidden = Mock(side_effect=AssertionError("Configured password is available"))
    monkeypatch.setattr("getpass.getpass", hidden)
    args = invocation(args)
    selected = tenant_auth.settings(args)
    assert selected["username"] == "alice@company.test"
    assert tenant_auth.browser_credentials(selected)["password"] == SECRET
    assert confirm.call_count == 2
    assert "Use these login settings?" in confirm.call_args_list[0].args[0]
    assert "Sign-in method" in confirm.call_args_list[1].args[0]
    assert SECRET not in repr(selected) + capsys.readouterr().err
    hidden.assert_not_called()


def test_interactive_can_edit_configuration_defaults(tmp_path, monkeypatch):
    args = configured_arguments(
        tmp_path,
        ["login", "--session", "alice", "-i"],
        {
            "url": TENANT,
            "login-origin": LOGIN,
            "identities": {
                "alice": {
                    "username": "alice",
                    "password-env": "QE_ALICE",
                    "login-idp": "old-company",
                }
            },
        },
    )
    answers = iter(["n", "password", "bob"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setenv("QE_ALICE", SECRET)
    args = invocation(args)
    config = tenant_auth.settings(args)
    assert config["username"] == "bob"
    # The configured trusted origin is kept, not asked; --login-origin overrides it.
    assert config["login_origin"] == LOGIN
    # The company IdP comes from the email domain; a configured alias is kept, not asked.
    assert config["login_idp"] == "old-company"
    # A configured password variable is kept, not asked; --password-env overrides it.
    assert config["password_env"] == "QE_ALICE"
    assert "--password-env" in args.replay_flags("tenant")


def test_interactive_collects_missing_details_and_keeps_hidden_password_private(
    tmp_path, monkeypatch
):

    args = arguments(tmp_path, "-i")
    answers = iter(["qe-alice", "password", "alice@company.test", LOGIN, ""])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    hidden = Mock(return_value=SECRET)
    monkeypatch.setattr("getpass.getpass", hidden)
    args = invocation(args)
    config = tenant_auth.settings(args)
    assert config["session"] == "qe-alice"
    assert tenant_auth.browser_credentials(config)["password"] == SECRET
    assert "password_input" in config and SECRET not in repr(config)
    assert SECRET not in repr(args.replay_flags("tenant"))
    hidden.assert_called_once()


@pytest.mark.parametrize("responses", [["y", ""], ["y", "password"]])
def test_interactive_sign_in_defaults_to_password(tmp_path, monkeypatch, responses):
    args = configured_arguments(
        tmp_path,
        ["login", "--session", "alice", "-i"],
        {
            "url": TENANT,
            "login-origin": LOGIN,
            "identities": {"alice": {"username": "alice", "password-env": "QE_ALICE"}},
        },
    )
    monkeypatch.setenv("QE_ALICE", SECRET)
    answers = iter(responses)
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    args = invocation(args)
    config = tenant_auth.settings(args)
    assert not config.get("manual_login")
    assert tenant_auth.browser_credentials(config)["password"] == SECRET


@pytest.mark.parametrize("responses", [["n", "browser"], ["y", "browser"]])
def test_interactive_can_choose_manual_browser_instead_of_configured_password(
    tmp_path, monkeypatch, responses
):
    args = configured_arguments(
        tmp_path,
        ["login", "--session", "alice", "-i"],
        {
            "url": TENANT,
            "login-origin": LOGIN,
            "identities": {"alice": {"username": "alice", "password-env": "QE_ALICE"}},
        },
    )
    answers = iter(responses)
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(
        "getpass.getpass",
        Mock(side_effect=AssertionError("Manual browser login must not collect a password")),
    )
    args = invocation(args)
    config = tenant_auth.settings(args)
    assert config["manual_login"] and "username" not in config
    assert tenant_auth.browser_credentials(config) is None


def test_interactive_sole_config_identity_is_offered_as_default(tmp_path, monkeypatch):
    args = configured_arguments(
        tmp_path,
        ["login", "-i"],
        {
            "url": TENANT,
            "login-origin": LOGIN,
            "identities": {"alice": {"username": "alice", "password-env": "QE_PASSWORD"}},
        },
    )
    monkeypatch.setenv("QE_PASSWORD", SECRET)
    prompts = []

    def accept(label):
        prompts.append(label)
        return ""

    monkeypatch.setattr("builtins.input", accept)
    assert tenant_auth.settings(args)["session"] == "alice"
    assert "[alice]" in prompts[0] and len(prompts) == 3


def test_removed_non_interactive_flag_is_rejected():
    with pytest.raises(SystemExit) as error:
        parser().parse_args(["login", "--non-interactive"])
    assert error.value.code == 2


def test_hidden_interactive_password_never_enters_audit_or_replay(tmp_path, monkeypatch):
    import json
    from contextlib import contextmanager

    from ai_grid_e2e import session_cli
    from ai_grid_e2e.cli import main

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("getpass.getpass", lambda _: SECRET)
    answers = iter(["alice", TENANT, "password", "alice@company.test", LOGIN, "", ""])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))

    @contextmanager
    def connection(config, *, interactive, sign_in):
        assert interactive and sign_in
        assert tenant_auth.browser_credentials(config)["password"] == SECRET
        yield SimpleNamespace(identity={"sub": "alice-id"})

    monkeypatch.setattr(session_cli, "user_connection", connection)
    assert main(["login", "-i"]) == 0
    log = next((tmp_path / ".logs").glob("*.log")).read_text()
    assert SECRET not in log
    events = [json.loads(line) for line in log.splitlines()]
    execution = next(item for item in events if item["event"] == "execution")
    assert "--interactive" in execution["replay_argv"]
    assert "--username" in execution["replay_argv"]
    assert "--password-env" not in execution["replay_argv"]


def test_interactive_skips_login_questions_for_a_signed_in_session(tmp_path, monkeypatch):
    args = configured_arguments(
        tmp_path, ["login", "--session", "alice", "-i"], {"url": TENANT, "login-origin": LOGIN}
    )
    monkeypatch.setattr(
        "builtins.input", Mock(side_effect=AssertionError("A live session needs no login"))
    )
    monkeypatch.setattr(
        "getpass.getpass", Mock(side_effect=AssertionError("A live session needs no password"))
    )
    monkeypatch.setattr(tenant_auth, "session_is_live", lambda *_: True)
    config = tenant_auth.settings(invocation(args))
    assert config["session"] == "alice"
    assert "password_input" not in config


def test_session_is_live_reads_only_the_named_authenticated_session(tmp_path, monkeypatch):
    args = invocation(configured_arguments(tmp_path, ["login", "-i"], {"url": TENANT}))
    states = {"alice": "authenticated", "bob": "closed"}
    monkeypatch.setattr(
        "ai_grid_e2e.browser_sessions.session_inventory",
        lambda selected: [{"session": selected["session"], "state": states[selected["session"]]}],
    )
    assert tenant_auth.session_is_live(args, None, {"url": TENANT}, "alice")
    assert not tenant_auth.session_is_live(args, None, {"url": TENANT}, "bob")
    assert not tenant_auth.session_is_live(args, None, {}, "alice")
