"""Library factories resolve identities and scope configured mutation protections."""

from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import Mock

import pytest

from ai_grid_e2e import directory_access, tenant_auth, tenant_connection
from ai_grid_e2e.cli import parser
from ai_grid_e2e.cluster_discovery import ClusterAccess
from ai_grid_e2e.directory_access import (
    DirectoryOverrides,
    DirectoryTarget,
    open_directory,
    resolve_directory,
)
from ai_grid_e2e.environment import Environment, load_environment
from ai_grid_e2e.errors import AgError, ConfigError
from ai_grid_e2e.keycloak.realm import RealmOptions
from ai_grid_e2e.keycloak.target import Target
from ai_grid_e2e.policy import is_protected, protection_scope
from ai_grid_e2e.provider_access import open_provider
from ai_grid_e2e.resource_cli import cluster_guard
from ai_grid_e2e.tenant_access import TenantOverrides, open_tenant, resolve_tenant


@pytest.fixture
def environment(tmp_path, monkeypatch):
    path = tmp_path / "environment.yaml"
    path.write_text("""\
apiVersion: ai-grid.io/v1alpha1
kind: Config
current-context: grid
contexts:
  - name: grid
    context:
      clusters: [hub-context]
      provider:
        url: https://provider.test
        token-env: QE_PROVIDER_TOKEN
      tenant:
        url: https://tenant.test
        login-origin: https://keycloak.test
        identities:
          alice:
            username: alice@qe.test
            password-env: QE_ALICE_PASSWORD
            login-idp: qe-company
      protected:
        realms: [production-company]
        clusters: [production-inference]
        organizations: [production-organization]
""")
    monkeypatch.setenv("QE_PROVIDER_TOKEN", "offline-provider-token")
    monkeypatch.setenv("QE_DIRECTORY_TOKEN", "offline-directory-token")
    with protection_scope({}):
        yield Environment.load(path), path


def test_neutral_loader_preserves_ambient_policy(environment):
    _, path = environment
    with protection_scope({"realms": ("other-environment",)}):
        loaded = load_environment(path, "grid")
        assert loaded.source == path.resolve()
        assert loaded.selected_context == "grid"
        assert is_protected("realm", "other-environment")
        assert not is_protected("realm", "production-company")


def test_provider_library_refuses_configured_cluster_before_transport(environment):
    env, _ = environment
    with open_provider(env) as provider:
        provider.items = Mock(side_effect=AssertionError("No transport expected"))
        cluster = {"id": "production-inference"}
        with pytest.raises(AgError, match="protected"):
            cluster_guard(provider, cluster, cluster)
        provider.items.assert_not_called()
        assert is_protected("cluster", "hub")
    assert not is_protected("cluster", "production-inference")


def test_directory_library_refuses_configured_realm_before_transport(environment):
    env, _ = environment
    target = DirectoryOverrides(url="https://keycloak.test", token_env="QE_DIRECTORY_TOKEN")
    with open_directory(env, target) as (directory, _):
        directory.http.request = Mock(side_effect=AssertionError("No transport expected"))
        with pytest.raises(AgError, match="protected"):
            RealmOptions("production-company").validate()
        directory.http.request.assert_not_called()
        assert is_protected("realm", "saas")
    assert not is_protected("realm", "production-company")


def test_nested_factories_restore_policy_after_error(environment):
    env, _ = environment
    other = replace(env, protected={"clusters": ("other-inference",)})
    with open_provider(env):
        with pytest.raises(RuntimeError, match="test failure"):
            with open_provider(other):
                assert is_protected("cluster", "other-inference")
                assert not is_protected("cluster", "production-inference")
                raise RuntimeError("test failure")
        assert is_protected("cluster", "production-inference")
        assert not is_protected("cluster", "other-inference")
    assert not is_protected("cluster", "production-inference")


def test_factory_snapshots_mutable_environment_policy(environment):
    env, _ = environment
    with open_provider(env):
        env.protected.clear()
        assert is_protected("cluster", "production-inference")
    assert not is_protected("cluster", "production-inference")


def test_tenant_library_scopes_identity_and_protections(environment, monkeypatch):
    env, _ = environment
    sentinel = object()

    @contextmanager
    def transport(config, *, interactive, sign_in):
        assert sign_in  # The library may sign in test users; CLI commands may not.
        assert config["username"] == "alice@qe.test"
        assert config["login_idp"] == "qe-company"
        assert config["ephemeral"] and not interactive
        assert is_protected("organization", "production-organization")
        yield sentinel

    monkeypatch.setattr(tenant_connection, "_user_connection", transport)
    with open_tenant(env, TenantOverrides(identity="alice", ephemeral=True)) as tenant:
        assert tenant is sentinel
    assert not is_protected("organization", "production-organization")


def test_tenant_cli_and_library_share_identity_and_session_scope(environment):
    env, path = environment
    config = resolve_tenant(env, TenantOverrides(identity="alice", ephemeral=True))
    args = parser().parse_args(["login", "-e", str(path), "--session", "alice"])
    cli_config = tenant_auth.settings(args)
    for field in (
        "url",
        "username",
        "password_env",
        "login_origin",
        "login_idp",
        "environment_scope",
    ):
        assert config[field] == cli_config[field]
    assert config["ephemeral"] and not cli_config["ephemeral"]
    assert "identities" not in config
    assert "username" not in env.tenant
    assert env.tenant["identities"]["alice"]["username"] == "alice@qe.test"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (TenantOverrides(identity="unknown"), "configured tenant identity"),
        (TenantOverrides(identity="alice", user_token_env="TOKEN"), "not both"),
        (TenantOverrides(username="bob"), "together"),
    ],
)
def test_tenant_resolution_rejects_invalid_identity_without_transport(
    environment, overrides, message
):
    env, _ = environment
    with pytest.raises(ConfigError, match=message):
        resolve_tenant(env, overrides)


def test_directory_resolution_leaves_inputs_unchanged(environment, listed_contexts, monkeypatch):
    env, _ = environment
    overrides = DirectoryOverrides()
    hub = env.access(context="hub-context")
    monkeypatch.setattr(
        directory_access,
        "find_targets",
        lambda *a, **kw: [Target(hub, "identity", "keycloak", "https://keycloak.test")],
    )
    target = resolve_directory(env, overrides)
    assert (target.namespace, target.context, target.access) == ("identity", "hub-context", hub)
    assert overrides.context is None


def test_directory_ambiguity_fails_without_prompting(environment, monkeypatch):
    env, _ = environment
    targets = [
        Target(ClusterAccess(name, name), "identity", "keycloak", f"https://{name}.test")
        for name in ("one", "two")
    ]
    monkeypatch.setattr(directory_access, "find_targets", lambda *a, **kw: targets)
    with pytest.raises(ConfigError, match="Multiple Keycloak Routes"):
        resolve_directory(env, DirectoryOverrides())


def test_directory_refuses_unlisted_context_before_cluster_access(environment, monkeypatch):
    env, _ = environment
    monkeypatch.setattr(
        "ai_grid_e2e.environment.oc", Mock(side_effect=AssertionError("No oc expected"))
    )
    with pytest.raises(ConfigError, match="not listed"):
        resolve_directory(env, DirectoryOverrides(context="someone-elses-context"))


def test_directory_endpoint_mismatch_stops_before_credentials(
    environment, listed_contexts, monkeypatch
):
    env, _ = environment
    monkeypatch.setattr(
        directory_access.discovery, "discover_url", lambda *a: "https://actual.test"
    )
    credentials = Mock(side_effect=AssertionError("Credentials must not be read"))
    target = DirectoryTarget(context="hub-context", url="https://wrong.test")
    with pytest.raises(ConfigError, match="differs"):
        with open_directory(env, target, credential_loader=credentials):
            pytest.fail("Must not open")
    credentials.assert_not_called()
    assert not is_protected("realm", "production-company")


def test_directory_read_only_rejects_delete_before_transport(environment):
    env, _ = environment
    target = DirectoryOverrides(url="https://keycloak.test", token_env="QE_DIRECTORY_TOKEN")
    with open_directory(env, target, read_only=True) as (directory, _):
        directory.http.request = Mock(side_effect=AssertionError("No transport expected"))
        with pytest.raises(AgError, match="GET"):
            directory.api("/admin/realms/qe-company", "DELETE")
        directory.http.request.assert_not_called()
