"""Regression checks for shared policy, layering and reusable library interfaces."""

import ast
import ssl
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

import pytest

from ai_grid_e2e import connections, provider_cli
from ai_grid_e2e.cli import parser
from ai_grid_e2e.directory_access import DirectoryTarget, directory_credentials
from ai_grid_e2e.environment import Environment
from ai_grid_e2e.errors import ConfigError, ValidationError
from ai_grid_e2e.inference import build_chat_request
from ai_grid_e2e.private_files import secrets_root, state_root
from ai_grid_e2e.provider_access import ProviderTarget, resolve_provider
from ai_grid_e2e.tenant import subscription_view


def test_library_and_command_imports_obey_layering():
    package = Path(__file__).resolve().parents[2] / "src" / "ai_grid_e2e"
    domain = {
        "environment",
        "connections",
        "cluster_discovery",
        "provider",
        "tenant",
        "tenant_connection",
        "models",
        "subscriptions",
        "inference",
        "patching",
        "organizations",
        "provider_resources",
        "network",
    }
    violations = []
    for path in package.rglob("*.py"):
        library = path.stem in domain or path.stem.endswith("_access") or "keycloak" in path.parts
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                imports = [node.module or ""]
                if node.module == "ai_grid_e2e":
                    imports.extend("ai_grid_e2e." + alias.name for alias in node.names)
            elif isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            else:
                continue
            for name in imports:
                if name.startswith("ai_grid_e2e.keycloak") and not (
                    "keycloak" in path.parts
                    or path.stem
                    in {
                        "directory_access",
                        "directory_cli",
                        "realm_cli",
                        "subscription_cli",
                        "group_picker",
                    }
                ):
                    violations.append(f"{path.name}:{node.lineno} imports reference IdP: {name}")
                if library and (
                    name == "argparse"
                    or name.startswith("ai_grid_e2e.")
                    and (
                        name.endswith("_cli")
                        or name
                        in {
                            "ai_grid_e2e.cli",
                            "ai_grid_e2e.tenant_auth",
                            "ai_grid_e2e.configuration",
                        }
                    )
                ):
                    violations.append(f"{path.name}:{node.lineno} imports {name}")
                if path.stem.endswith("_cli") and name == "ai_grid_e2e.cli":
                    violations.append(f"{path.name}:{node.lineno} imports root cli")
    assert violations == []


def test_cluster_access_is_built_only_from_listed_contexts():
    """Only the environment gate builds ClusterAccess, and only oc() starts oc."""
    package = Path(__file__).resolve().parents[2] / "src" / "ai_grid_e2e"
    builders = sorted(
        path.name
        for path in package.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", getattr(node.func, "attr", None)) == "ClusterAccess"
    )
    assert builders == ["environment.py"]
    runners = sorted(path.name for path in package.rglob("*.py") if '["oc"' in path.read_text())
    assert runners == ["cluster_discovery.py"]


def test_http_policy_ignores_proxy_environment_and_disables_redirects(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://unexpected-proxy.test:8080")
    factory = Mock()
    monkeypatch.setattr(connections.httpx, "Client", factory)
    verify = connections.tls_context()
    connections.http_client(verify=verify, base_url="https://provider.test/")
    assert factory.call_args.kwargs["trust_env"] is False
    assert factory.call_args.kwargs["follow_redirects"] is False
    assert isinstance(verify, ssl.SSLContext) and verify.verify_mode == ssl.CERT_REQUIRED


def test_unreadable_ca_fails_closed(tmp_path):
    with pytest.raises(ConfigError) as failure:
        connections.tls_context(str(tmp_path / "missing.pem"))
    assert failure.value.category == "configuration_error"
    assert connections.tls_context(insecure=True) is False


def test_provider_command_uses_resolved_snapshot_once(monkeypatch, tmp_path):
    environment = Environment(
        [], provider={"url": "https://original.test", "token_env": "QE_TOKEN"}
    )
    monkeypatch.setenv("QE_TOKEN", "offline-token")
    monkeypatch.setattr(provider_cli, "load_environment", lambda _: environment)
    resolver = Mock(wraps=resolve_provider)
    monkeypatch.setattr(provider_cli, "resolve_provider", resolver)
    args = parser().parse_args(["list", "models", "--as", "provider", "-e", str(tmp_path / "env")])
    args = provider_cli.resolve_provider_target(args)
    assert isinstance(args.command_context.provider_target, ProviderTarget)
    environment.provider["url"] = "https://changed-after-resolution.test"
    with provider_cli.provider_connection(args) as provider:
        assert provider.base == "https://original.test"
    assert resolver.call_count == 1


def test_explicit_storage_roots_survive_working_directory_changes(monkeypatch, tmp_path):
    monkeypatch.setenv("AG_STATE_DIR", str(tmp_path / "owned"))
    monkeypatch.setenv("AG_SECRETS_DIR", str(tmp_path / "secret"))
    before = state_root(), secrets_root()
    other = tmp_path / "elsewhere"
    other.mkdir()
    monkeypatch.chdir(other)
    assert (state_root(), secrets_root()) == before


def test_unconfigured_storage_preserves_existing_locations(monkeypatch, tmp_path):
    monkeypatch.delenv("AG_STATE_DIR", raising=False)
    monkeypatch.delenv("AG_SECRETS_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert state_root() == tmp_path / ".state"
    assert secrets_root() == tmp_path / ".secrets"


def test_subscription_views_normalize_without_rewriting_native_resources():
    portal = {
        "name": "qe-sub",
        "tokenMetadata": {"organizationId": "org-id"},
        "modelRefs": [{"name": "smoll", "tokenRateLimits": [{"limit": 10, "window": "1m"}]}],
    }
    api = {
        "subscription_id_header": "qe-sub",
        "organization_id": "org-id",
        "model_refs": [{"name": "smoll", "token_rate_limits": [{"limit": 10, "window": "1m"}]}],
    }
    original = deepcopy(portal)
    left, right = subscription_view(portal), subscription_view(api)
    assert (left.name, left.organization_id, left.model_refs[0]["token_rate_limits"]) == (
        right.name,
        right.organization_id,
        right.model_refs[0]["token_rate_limits"],
    )
    assert left.native is portal and portal == original


def test_chat_request_keeps_input_and_extra_backend_fields():
    body = {"messages": [{"role": "user", "content": "Hello"}], "temperature": 0.3}
    original = deepcopy(body)
    result = build_chat_request("smoll", body, stream=True)
    assert result["model"] == "smoll" and result["stream"] is True
    assert result["temperature"] == 0.3 and body == original
    with pytest.raises(ValidationError):
        build_chat_request("smoll", {"model": "other", "messages": body["messages"]})
    with pytest.raises(ValidationError):
        build_chat_request("smoll", {**body, "stream": "yes"})


def test_configuration_error_exposes_field_without_secret_details():
    error = ConfigError("Configure the provider endpoint.", field="provider.url")
    assert error.as_dict() == {
        "category": "configuration_error",
        "message": "Configure the provider endpoint.",
        "field": "provider.url",
    }


def test_read_only_directory_never_uses_bootstrap_or_admin_password(monkeypatch):
    from ai_grid_e2e import directory_access

    monkeypatch.delenv("QE_UNUSED_TOKEN", raising=False)
    monkeypatch.setenv("QE_ADMIN", "admin")
    monkeypatch.setenv("QE_ADMIN_PASSWORD", "offline-admin-password")
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "offline-master-admin-token")
    monkeypatch.delenv("AI_GRID_DIRECTORY_READ_TOKEN", raising=False)
    bootstrap = Mock(side_effect=AssertionError("Read discovery cannot read admin Secrets"))
    monkeypatch.setattr(directory_access.discovery, "bootstrap_credentials", bootstrap)
    target = DirectoryTarget(
        context="hub",
        token_env="QE_UNUSED_TOKEN",
        admin_user_env="QE_ADMIN",
        admin_password_env="QE_ADMIN_PASSWORD",
    )
    with pytest.raises(ConfigError) as error:
        directory_credentials(target, read_only=True)
    assert error.value.field == "keycloak.read-credentials"
    bootstrap.assert_not_called()
    with pytest.raises(ConfigError):
        directory_credentials(DirectoryTarget(context="hub"), read_only=True)


def test_read_only_directory_accepts_explicit_service_account_reference(monkeypatch):
    monkeypatch.delenv("QE_UNUSED_TOKEN", raising=False)
    monkeypatch.setenv("QE_DISCOVERY_SECRET", "offline-service-account-secret")
    target = DirectoryTarget(
        token_env="QE_UNUSED_TOKEN",
        client_id="qe-group-reader",
        client_secret_env="QE_DISCOVERY_SECRET",
        auth_realm="saas",
    )
    assert directory_credentials(target, read_only=True) == {
        "client_id": "qe-group-reader",
        "client_secret": "offline-service-account-secret",
    }
