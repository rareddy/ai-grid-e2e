"""Provider discovery uses explicit contexts and keeps token values out of logs."""

from unittest.mock import patch

import pytest
import yaml

from ai_grid_e2e import connections
from ai_grid_e2e.cli import parser
from ai_grid_e2e.cluster_discovery import ClusterAccess
from ai_grid_e2e.environment import Cluster, Environment
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.provider_cli import provider_connection, resolve_provider_target


def arguments(*extra):
    args = parser().parse_args(
        ["create", "subscription", "qe-standard", "--organization", "qe-company", *extra]
    )
    args.original_kubeconfig = args.kubeconfig
    return args


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("AI_GRID_PROVIDER_TOKEN", raising=False)
    monkeypatch.delenv("CUSTOM_PROVIDER_TOKEN", raising=False)


def hub_environment(tmp_path, *contexts):
    """An environment file listing one cluster per kubeconfig context."""
    path = tmp_path / "environment.yaml"
    clusters = [{"name": c, "cluster": {"role": "hub", "kube-context": c}} for c in contexts]
    path.write_text(
        yaml.safe_dump(
            {
                "apiVersion": "ai-grid.io/v1alpha1",
                "kind": "Config",
                "current-context": "grid",
                "clusters": clusters,
                "contexts": [{"name": "grid", "context": {"clusters": list(contexts)}}],
            }
        )
    )
    return str(path)


def test_default_provider_route_uses_hosting_context_token(tmp_path, listed_contexts):
    args = arguments("-e", hub_environment(tmp_path, "hub"), "--context", "hub")
    with (
        patch(
            "ai_grid_e2e.provider_access.discovery.discover_url",
            return_value="https://provider.test",
        ) as discover,
        patch("ai_grid_e2e.provider_access.discovery.oc", return_value="private-token") as oc,
    ):
        with provider_connection(args) as provider:
            assert provider.base == "https://provider.test"
    hub = ClusterAccess("hub", "hub")
    discover.assert_called_once_with(hub, "ai-grid-provider-console", "ai-grid-provider-console")
    oc.assert_called_once_with(["whoami", "--show-token"], hub)


def test_unlisted_context_is_refused_before_cluster_access(tmp_path):
    args = arguments("-e", hub_environment(tmp_path, "hub"), "--context", "other")
    with patch("ai_grid_e2e.environment.oc", side_effect=AssertionError("No oc expected")):
        with pytest.raises(KeycloakError, match="not listed"):
            with provider_connection(args):
                pass
    args = arguments("--context", "hub")  # no environment file at all
    with pytest.raises(KeycloakError, match="needs an environment file"):
        with provider_connection(args):
            pass


def test_mismatched_provider_url_stops_before_reading_token(tmp_path, listed_contexts):
    args = arguments(
        "-e",
        hub_environment(tmp_path, "hub"),
        "--context",
        "hub",
        "--provider-url",
        "https://wrong.test",
    )
    with (
        patch(
            "ai_grid_e2e.provider_access.discovery.discover_url",
            return_value="https://provider.test",
        ),
        patch(
            "ai_grid_e2e.provider_access.discovery.oc",
            side_effect=AssertionError("Must not read token"),
        ),
    ):
        with pytest.raises(KeycloakError, match="differs"):
            with provider_connection(args):
                pass


def test_custom_provider_token_reference_must_exist():
    args = arguments(
        "--provider-url", "https://provider.test", "--provider-token-env", "CUSTOM_PROVIDER_TOKEN"
    )
    with pytest.raises(KeycloakError, match="CUSTOM_PROVIDER_TOKEN"):
        with provider_connection(args):
            pass


def test_direct_provider_url_uses_separate_environment_credential(monkeypatch):
    monkeypatch.setenv("AI_GRID_PROVIDER_TOKEN", "private-provider-token")
    args = arguments("--provider-url", "https://provider.test")
    with patch(
        "ai_grid_e2e.provider_access.discovery.oc",
        side_effect=AssertionError("No cluster read needed"),
    ):
        with provider_connection(args) as provider:
            assert provider.base == "https://provider.test"


def test_separate_provider_context_uses_its_own_connection(tmp_path, listed_contexts):
    file = tmp_path / "environment.yaml"
    file.touch()
    environment = Environment(
        [Cluster("provider", "hub", "provider-hub"), Cluster("keycloak", "ingress", "kc-host")],
        provider={"context": "provider-hub", "namespace": "console", "route": "provider"},
    )
    kubeconfig = tmp_path / "kubeconfig"
    kubeconfig.touch()
    args = arguments("-e", str(file), "--context", "kc-host", "--kubeconfig", str(kubeconfig))
    with (
        patch("ai_grid_e2e.configuration.Environment.load", return_value=environment),
        patch(
            "ai_grid_e2e.provider_access.discovery.discover_url",
            return_value="https://provider.test",
        ) as discover,
        patch("ai_grid_e2e.provider_access.discovery.oc", return_value="provider-token") as oc,
    ):
        selected = resolve_provider_target(args, directory_selection=True)
        with provider_connection(selected):
            pass
    hub = ClusterAccess("provider", "provider-hub", str(kubeconfig.resolve()))
    discover.assert_called_once_with(hub, "console", "provider")
    oc.assert_called_once_with(["whoami", "--show-token"], hub)


def test_library_resolves_environment_without_namespace_or_mutating_inputs():
    from ai_grid_e2e.provider_access import ProviderOverrides, resolve_provider

    environment = Environment(
        [Cluster("hub", "hub", "hub-context"), Cluster("inference", "inference", "inf-context")],
        provider={"namespace": "console", "token_env": "CUSTOM_PROVIDER_TOKEN"},
    )
    overrides = ProviderOverrides(route="custom-route")
    target = resolve_provider(environment, overrides)
    assert target.context == "hub-context"
    assert target.namespace == "console" and target.route == "custom-route"
    assert target.token_env == "CUSTOM_PROVIDER_TOKEN"
    assert overrides.context is None and "context" not in environment.provider


def test_library_hosting_cluster_overrides_configured_context():
    from ai_grid_e2e.provider_access import ProviderOverrides, resolve_provider

    environment = Environment(
        [Cluster("hub", "hub", "hub-context"), Cluster("other", "hub", "other-context")],
        provider={"context": "hub-context"},
    )
    target = resolve_provider(environment, ProviderOverrides(cluster="other"))
    assert target.context == "other-context"
    assert resolve_provider(environment, target) == target


def test_library_opens_configured_provider_with_no_cli_import_or_cluster_reads(monkeypatch):
    import httpx

    from ai_grid_e2e import provider_access
    from ai_grid_e2e.provider_access import ProviderOverrides, open_provider

    monkeypatch.setenv("QE_LIBRARY_TOKEN", "private-library-token")
    monkeypatch.setattr(
        provider_access.discovery, "oc", lambda *a, **kw: pytest.fail("No cluster access")
    )
    environment = Environment(
        [], provider={"url": "https://provider.test", "token_env": "QE_LIBRARY_TOKEN"}
    )
    client = httpx.Client
    calls = []

    def handle(request):
        calls.append(request)
        assert request.headers["Authorization"] == "Bearer private-library-token"
        return httpx.Response(200, json={"items": [], "size": 0, "total": 0})

    monkeypatch.setattr(
        connections.httpx,
        "Client",
        lambda **kw: client(transport=httpx.MockTransport(handle), **kw),
    )
    with open_provider(environment, ProviderOverrides()) as provider:
        assert provider.items("Models") == []
    assert len(calls) == 1


def test_keycloak_error_remains_a_compatibility_export_only():
    from ai_grid_e2e.errors import AgError
    from ai_grid_e2e.keycloak.transport import KeycloakError

    assert KeycloakError is AgError


def provider_environment(**identities):
    return Environment(
        [Cluster("hub", "hub", "hub-context")],
        provider={
            "url": "https://provider.test",
            "login_origin": "https://oauth.hub.test",
            "identities": identities,
        },
    )


def test_provider_identity_selects_its_token_reference():
    from ai_grid_e2e.provider_access import ProviderOverrides, resolve_provider

    environment = provider_environment(unauthorized={"token_env": "QE_UNAUTHORIZED_TOKEN"})
    target = resolve_provider(environment, ProviderOverrides(identity="unauthorized"))
    assert target.token_env == "QE_UNAUTHORIZED_TOKEN" and target.identity == "unauthorized"
    explicit = ProviderOverrides(identity="unauthorized", token_env="CUSTOM_PROVIDER_TOKEN")
    assert resolve_provider(environment, explicit).token_env == "CUSTOM_PROVIDER_TOKEN"


def test_unknown_or_browser_only_provider_identity_is_rejected_for_api_calls():
    from ai_grid_e2e.errors import ConfigError
    from ai_grid_e2e.provider_access import ProviderOverrides, resolve_provider

    environment = provider_environment(
        console={"username": "grid-admin", "password_env": "QE_CONSOLE_PASSWORD"}
    )
    with pytest.raises(ConfigError, match="no token-env"):
        resolve_provider(environment, ProviderOverrides(identity="console"))
    with pytest.raises(ConfigError, match="provider.identities"):
        resolve_provider(environment, ProviderOverrides(identity="missing"))


def test_selected_identity_never_falls_back_to_hosting_context_login(monkeypatch):
    from ai_grid_e2e import provider_access
    from ai_grid_e2e.errors import ConfigError
    from ai_grid_e2e.provider_access import ProviderOverrides, open_provider

    monkeypatch.setattr(
        provider_access.discovery, "oc", lambda *a, **kw: pytest.fail("No admin token fallback")
    )
    environment = provider_environment(
        unauthorized={"token_env": "AI_GRID_PROVIDER_TOKEN", "username": "no-role"}
    )
    with pytest.raises(ConfigError, match="AI_GRID_PROVIDER_TOKEN"):
        with open_provider(environment, ProviderOverrides(identity="unauthorized")):
            pass


def test_provider_identity_reference_uses_provider_login_origin_default():
    from ai_grid_e2e.provider_access import provider_identity

    environment = provider_environment(
        admin={"username": "grid-admin", "password_env": "QE_PASSWORD", "login_idp": "htpasswd"},
        other={"token_env": "QE_TOKEN", "login_origin": "https://other.test"},
    )
    admin = provider_identity(environment, "admin")
    assert admin.login_origin == "https://oauth.hub.test" and admin.login_idp == "htpasswd"
    assert provider_identity(environment, "other").login_origin == "https://other.test"
    assert "QE_PASSWORD" in repr(admin) and "secret" not in repr(admin).lower()


def test_cli_provider_identity_reaches_overrides_and_replay(monkeypatch, tmp_path):
    monkeypatch.setenv("QE_UNAUTHORIZED_TOKEN", "private-token")
    file = tmp_path / "environment.yaml"
    file.touch()
    environment = provider_environment(unauthorized={"token_env": "QE_UNAUTHORIZED_TOKEN"})
    args = arguments("-e", str(file), "--provider-identity", "unauthorized")
    with patch("ai_grid_e2e.configuration.Environment.load", return_value=environment):
        selected = resolve_provider_target(args)
    target = selected.state.provider_target
    assert target.identity == "unauthorized" and target.token_env == "QE_UNAUTHORIZED_TOKEN"
    replay = selected.replay_flags("provider")
    assert replay[replay.index("--provider-identity") + 1] == "unauthorized"
    assert "private-token" not in replay
