"""Shared configuration contracts across persona-specific utilities, without live access."""

from unittest.mock import Mock

import pytest

from ai_grid_e2e import cli_reference, configuration, tenant_auth
from ai_grid_e2e.cli import parser
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.query_cli import query_settings


@pytest.fixture
def environment_file(tmp_path):
    path = tmp_path / "grid.yaml"
    path.write_text(
        """apiVersion: ai-grid.io/v1alpha1
kind: Config
current-context: first
contexts:
- name: first
  context:
    clusters: [hub]
    provider: {url: 'https://provider.test'}
    tenant:
      url: https://first.test
      certificate-authority: ca.pem
      identities:
        alice: {username: alice, password-env: QE_ALICE_PASSWORD}
- name: second
  context:
    clusters: [other-hub]
    tenant: {url: 'https://second.test'}
"""
    )
    return path


def arguments(command, *options):
    if command == "query":
        return parser().parse_args(
            ["query", "model", "--api-key-env", "QE_KEY", "--request-file", "chat.json", *options]
        )
    return parser().parse_args([*command.split(), *options])


@pytest.mark.parametrize(
    "command",
    [
        "create realm",
        "create subscription",
        "create organization",
        "deploy model",
        "get models",
        "get subscriptions",
        "create api-key",
        "login",
        "get usage",
        "query",
    ],
)
def test_missing_explicit_file_fails_consistently(tmp_path, command):
    args = arguments(command, "-e", str(tmp_path / "missing.yaml"))
    with pytest.raises(KeycloakError, match="selected environment file does not exist"):
        configuration.load_environment(args)


def test_absent_default_file_is_optional_but_context_selection_requires_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    args = arguments("query")
    assert configuration.load_environment(args) is None
    args.environment_context = "missing"
    with pytest.raises(KeycloakError, match="selected environment file does not exist"):
        configuration.load_environment(args)


@pytest.mark.parametrize("command", ["query", "get models", "create api-key"])
def test_shared_gateway_overrides_and_context_defaults(environment_file, command, monkeypatch):
    monkeypatch.setattr("builtins.input", Mock(side_effect=AssertionError("No prompts")))
    args = arguments(command, "-e", str(environment_file), "--environment-context", "second")
    resolve = query_settings if command == "query" else tenant_auth.settings
    assert resolve(args)["url"] == "https://second.test"
    args = arguments(command, "-e", str(environment_file), "--tenant-url", "https://override.test")
    args = invocation(args)
    config = resolve(args)
    assert args.environment_context == "first"
    assert config["url"] == "https://override.test"
    assert config["ca_file"] == str(environment_file.parent / "ca.pem")
    args = args.with_options(tenant_ca_file="override.pem")
    assert resolve(args)["ca_file"] == "override.pem"


def test_inference_configuration_does_not_resolve_configured_identities(
    environment_file, monkeypatch
):
    monkeypatch.setattr(tenant_auth, "settings", Mock(side_effect=AssertionError("No sign-in")))
    args = arguments("query", "-e", str(environment_file))
    assert query_settings(args) == {
        "url": "https://first.test",
        "ca_file": str(environment_file.parent / "ca.pem"),
        "network": {},
    }
    for flag in ("--session", "--username", "--provider-token-env"):
        with pytest.raises(SystemExit):
            arguments("query", flag, "other-user")


def test_provider_directory_configuration_is_not_shared_mutable_state(environment_file):
    args = arguments("create subscription", "-e", str(environment_file))
    first = configuration.load_environment(args)
    first.clusters.clear()
    first.provider["url"] = "https://mutated.test"
    second = configuration.load_environment(args)
    assert second.clusters[0].context == "hub"
    assert second.provider["url"] == "https://provider.test"


def test_command_references_keep_common_option_tables_on_configuration_page():
    pages = cli_reference.pages()
    for name, page in pages.items():
        if name != "common-options.md":
            assert "| `--environment, -e ENVIRONMENT` |" not in page
        if name not in ("common-options.md", "configuration.md"):
            assert "[Common options](common-options.md)" in page
    assert "| `--environment, -e ENVIRONMENT` |" in pages["common-options.md"]
    assert "| `--request-file REQUEST_FILE` |" in pages["ag-query.md"]


def _provider_file(tmp_path, provider_yaml):
    path = tmp_path / "ai-grid.yaml"
    path.write_text(
        "apiVersion: ai-grid.io/v1alpha1\nkind: Config\ncurrent-context: local\n"
        "contexts:\n- name: local\n  context:\n    clusters: [hub]\n    provider:\n" + provider_yaml
    )
    return path


def test_provider_identities_load_as_references(tmp_path):
    from ai_grid_e2e.environment import Environment

    path = _provider_file(
        tmp_path,
        "      context: hub\n"
        "      login-origin: https://oauth.hub.test\n"
        "      identities:\n"
        "        cpa-admin:\n"
        "          username: grid-admin\n"
        "          password-env: QE_CPA_PASSWORD\n"
        "          token-env: QE_CPA_TOKEN\n"
        "          login-idp: htpasswd\n"
        "        unauthorized:\n"
        "          token-env: QE_UNAUTHORIZED_TOKEN\n",
    )
    provider = Environment.load(path).provider
    assert provider["login_origin"] == "https://oauth.hub.test"
    assert provider["identities"]["cpa-admin"] == {
        "username": "grid-admin",
        "password_env": "QE_CPA_PASSWORD",
        "token_env": "QE_CPA_TOKEN",
        "login_idp": "htpasswd",
    }
    assert provider["identities"]["unauthorized"] == {"token_env": "QE_UNAUTHORIZED_TOKEN"}


@pytest.mark.parametrize(
    "identity",
    [
        "          password: inline-value\n",
        "          password-env: QE_PASSWORD\n",
        "          username: only-a-name\n",
        "          token-env: ''\n",
    ],
)
def test_invalid_provider_identities_are_rejected(tmp_path, identity):
    from ai_grid_e2e.environment import Environment
    from ai_grid_e2e.errors import ConfigError

    header = "      context: hub\n      identities:\n        bad:\n"
    path = _provider_file(tmp_path, header + identity)
    with pytest.raises(ConfigError, match="Provider identity|Cannot load"):
        Environment.load(path)
