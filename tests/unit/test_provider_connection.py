"""Provider discovery uses explicit contexts and keeps token values out of logs."""

from contextlib import contextmanager
from unittest.mock import patch

import pytest

from ai_grid_e2e import connections
from ai_grid_e2e.cli import parser
from ai_grid_e2e.environment import Cluster, Connection, Environment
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


def test_default_provider_route_uses_hosting_context_token():
    args = arguments("--context", "hub")
    with (
        patch(
            "ai_grid_e2e.provider_access.discovery.discover_url",
            return_value="https://provider.test",
        ) as discover,
        patch("ai_grid_e2e.provider_access.discovery.oc", return_value="private-token") as oc,
    ):
        with provider_connection(args) as provider:
            assert provider.base == "https://provider.test"
    discover.assert_called_once_with(
        "hub", "ai-grid-provider-console", "ai-grid-provider-console", None
    )
    assert oc.call_args_list[-1].args == (["whoami", "--show-token"], "hub", None)
    assert len(oc.call_args_list) == 2  # Hosting API identity is verified first.


def test_mismatched_provider_url_stops_before_reading_token():
    args = arguments("--context", "hub", "--provider-url", "https://wrong.test")
    with (
        patch(
            "ai_grid_e2e.provider_access.discovery.discover_url",
            return_value="https://provider.test",
        ),
        patch(
            "ai_grid_e2e.provider_access.discovery.oc",
            side_effect=lambda arguments, *a: (
                "https://api.test\nfalse"
                if arguments[0] == "config"
                else pytest.fail("Must not read token")
            ),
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


def test_separate_provider_context_uses_its_own_connection(monkeypatch, tmp_path):
    file = tmp_path / "environment.yaml"
    file.touch()
    environment = Environment(
        [Cluster("provider", "hub", "provider-hub")],
        provider={"context": "provider-hub", "namespace": "console", "route": "provider"},
    )
    args = arguments("-e", str(file), "--context", "keycloak-host")
    args.kubeconfig = tmp_path / "keycloak-session-config"
    args.kubeconfig.touch()

    @contextmanager
    def connect(cluster):
        assert cluster.context == "provider-hub"
        yield Connection("provider", "provider-hub", "/tmp/provider-session-config")

    with (
        patch("ai_grid_e2e.configuration.Environment.load", return_value=environment),
        patch("ai_grid_e2e.provider_access.connect_cluster", connect),
        patch(
            "ai_grid_e2e.provider_access.discovery.discover_url",
            return_value="https://provider.test",
        ) as discover,
        patch("ai_grid_e2e.provider_access.discovery.oc", return_value="provider-token") as oc,
    ):
        selected = resolve_provider_target(args, directory_selection=True)
        with provider_connection(selected):
            pass
    discover.assert_called_once_with(
        "provider-hub", "console", "provider", "/tmp/provider-session-config"
    )
    oc.assert_called_once_with(
        ["whoami", "--show-token"], "provider-hub", "/tmp/provider-session-config"
    )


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
