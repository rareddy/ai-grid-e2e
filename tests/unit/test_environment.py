import json
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
import yaml

from ai_grid_e2e.cli import parser
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.directory_cli import resolve_target
from ai_grid_e2e.environment import Cluster, Connection, Environment, connect_cluster, login_token
from ai_grid_e2e.keycloak.target import find_targets
from ai_grid_e2e.keycloak.transport import KeycloakError


def write_environment(path: Path, **cluster) -> dict:
    data = {
        "apiVersion": "ai-grid.io/v1alpha1",
        "kind": "Config",
        "current-context": "local",
        "clusters": [{"name": "hub", "cluster": {"role": "hub", "kube-context": "hub", **cluster}}],
        "contexts": [{"name": "local", "context": {"clusters": ["hub"]}}],
    }
    path.write_text(yaml.safe_dump(data))
    return data


def test_example_environment_is_valid() -> None:
    environment = Environment.load(Path("examples/environment.example.yaml"))
    assert [c.context for c in environment.clusters] == [
        "ai-grid-hub",
        "ai-grid-ing-spoke",
        "ai-grid-inf-spoke",
    ]
    assert all(c.api_server is None and c.password is None for c in environment.clusters)


def test_inline_cluster_password_requires_private_file(tmp_path: Path) -> None:
    path = tmp_path / "local.yaml"
    write_environment(path, server="https://api.test", username="admin", password="secret")
    path.chmod(0o644)
    with pytest.raises(KeycloakError, match="0600"):
        Environment.load(path)
    path.chmod(0o600)
    cluster = Environment.load(path).clusters[0]
    assert "secret" not in repr(cluster)


def test_temporary_kubeconfig_keeps_token_private_and_is_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEST_CLUSTER_TOKEN", "private-token")
    cluster = Cluster(
        "hub", "hub", "test-hub", api_server="https://api.test", token_env="TEST_CLUSTER_TOKEN"
    )
    with connect_cluster(cluster) as connection:
        path = Path(str(connection.kubeconfig))
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.parent.stat().st_mode & 0o777 == 0o700
        assert json.loads(path.read_text())["users"][0]["user"]["token"] == "private-token"
    assert not path.exists()


def test_cluster_password_login_uses_https_not_process_arguments() -> None:
    client_class = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.test":
            assert "authorization" not in request.headers
            return httpx.Response(
                200, json={"authorization_endpoint": "https://oauth.test/oauth/authorize"}
            )
        assert request.url.host == "oauth.test"
        assert request.headers["Authorization"].startswith("Basic ")
        assert request.url.params["client_id"] == "openshift-challenging-client"
        return httpx.Response(
            302,
            headers={
                "Location": "https://client.test/#access_token=cluster-token&token_type=Bearer"
            },
        )

    def client(**kwargs):
        return client_class(**kwargs, transport=httpx.MockTransport(handler))

    with patch("ai_grid_e2e.environment.httpx.Client", side_effect=client):
        assert (
            login_token(
                Cluster(
                    "hub",
                    "hub",
                    "hub",
                    api_server="https://api.test",
                    username="admin",
                    password="password",
                )
            )
            == "cluster-token"
        )


@contextmanager
def existing_connection(cluster: Cluster):
    yield Connection(cluster.name, cluster.context)


def test_keycloak_can_be_found_on_any_of_multiple_ingress_clusters() -> None:
    environment = Environment(
        [
            Cluster("hub", "hub", "hub"),
            Cluster("ingress-1", "ingress", "ingress-1"),
            Cluster("ingress-2", "ingress", "ingress-2"),
            Cluster("inference", "inference", "inference"),
        ]
    )
    scanned = []

    def oc(args, context, kubeconfig):
        scanned.append(context)
        routes = (
            []
            if context != "ingress-2"
            else [
                {
                    "metadata": {"name": "company-keycloak", "namespace": "identity"},
                    "spec": {"host": "keycloak.test", "tls": {"termination": "edge"}},
                }
            ]
        )
        return json.dumps({"items": routes})

    with (
        ExitStack() as stack,
        patch("ai_grid_e2e.keycloak.target.connect_cluster", existing_connection),
        patch("ai_grid_e2e.keycloak.target.oc", side_effect=oc),
    ):
        targets = find_targets(environment, stack)
    assert scanned == ["hub", "ingress-1", "ingress-2", "inference"]
    assert targets[0].connection.name == "ingress-2"
    assert targets[0].namespace == "identity"


def test_incomplete_cluster_scan_does_not_claim_unique_placement() -> None:
    environment = Environment([Cluster("hub", "hub", "hub")])
    with (
        ExitStack() as stack,
        patch("ai_grid_e2e.keycloak.target.connect_cluster", existing_connection),
        patch("ai_grid_e2e.keycloak.target.oc", side_effect=KeycloakError("login expired")),
    ):
        with pytest.raises(KeycloakError, match="Cannot complete"):
            find_targets(environment, stack)


def test_environment_drives_target_and_namespace_without_questions(tmp_path: Path) -> None:
    path = tmp_path / "environment.yaml"
    write_environment(path)
    args = parser().parse_args(["create", "realm", "qe-example", "-e", str(path)])
    routes = {
        "items": [
            {
                "metadata": {"name": "keycloak", "namespace": "identity"},
                "spec": {
                    "host": "keycloak.test",
                    "tls": {"termination": "edge"},
                },
            }
        ]
    }
    with (
        ExitStack() as stack,
        patch("ai_grid_e2e.keycloak.target.connect_cluster", existing_connection),
        patch("ai_grid_e2e.keycloak.target.oc", return_value=json.dumps(routes)),
        patch("ai_grid_e2e.directory_access.connect_cluster", existing_connection),
        patch("builtins.input", side_effect=AssertionError("Must not prompt")),
    ):
        args = invocation(args)
        resolve_target(args, stack)
    assert args.context == "hub"
    assert args.namespace == "identity"
    assert args.url == "https://keycloak.test"


def test_ambiguous_keycloak_placement_needs_selection(tmp_path: Path) -> None:
    path = tmp_path / "environment.yaml"
    write_environment(path)
    args = parser().parse_args(["create", "realm", "qe-example", "-e", str(path)])
    routes = {
        "items": [
            {
                "metadata": {"name": name, "namespace": "identity"},
                "spec": {
                    "host": name + ".test",
                    "tls": {"termination": "edge"},
                },
            }
            for name in ("keycloak-a", "keycloak-b")
        ]
    }
    with (
        ExitStack() as stack,
        patch("ai_grid_e2e.keycloak.target.connect_cluster", existing_connection),
        patch("ai_grid_e2e.keycloak.target.oc", return_value=json.dumps(routes)),
    ):
        with pytest.raises(KeycloakError, match="Multiple Keycloak"):
            resolve_target(args, stack)


def test_current_context_limits_discovery_to_one_grid(tmp_path: Path) -> None:
    path = tmp_path / "environment.yaml"
    data = write_environment(path)
    data["clusters"].append(
        {"name": "other", "cluster": {"role": "ingress", "kube-context": "other-ingress"}}
    )
    data["contexts"].append(
        {
            "name": "other-grid",
            "context": {
                "clusters": ["other"],
                "keycloak": {"shared-realm": "customers"},
            },
        }
    )
    path.write_text(yaml.safe_dump(data))
    assert [c.name for c in Environment.load(path).clusters] == ["hub"]
    selected = Environment.load(path, "other-grid")
    assert [c.context for c in selected.clusters] == ["other-ingress"]
    assert selected.keycloak["shared_realm"] == "customers"
    data["current-context"] = "other-grid"
    path.write_text(yaml.safe_dump(data))
    assert [c.name for c in Environment.load(path).clusters] == ["other"]


@pytest.mark.parametrize(
    "change", ["missing-context", "missing-cluster", "wrong-kind", "duplicates"]
)
def test_invalid_grid_references_fail_before_cluster_access(tmp_path: Path, change: str) -> None:
    path = tmp_path / "environment.yaml"
    data = write_environment(path)
    if change == "missing-context":
        data["current-context"] = "missing"
    elif change == "missing-cluster":
        data["contexts"][0]["context"]["clusters"] = ["missing"]
    elif change == "wrong-kind":
        data["kind"] = "Other"
    else:
        data["clusters"].append(data["clusters"][0])
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(KeycloakError):
        Environment.load(path)


def test_kubeconfig_is_forwarded_without_copying_its_credentials(tmp_path: Path) -> None:
    path = tmp_path / "kubeconfig"
    path.write_text("private contents")
    cluster = Cluster("hub", None, "hub", kubeconfig=str(path))
    with patch("ai_grid_e2e.cluster_discovery.oc", return_value="https://api.test\nfalse") as oc:
        with connect_cluster(cluster) as connection:
            assert connection.kubeconfig == str(path)
            assert connection.context == "hub"
    assert oc.call_args.args[1:] == ("hub", str(path))
    assert path.read_text() == "private contents"


def test_cli_applies_custom_kubeconfig_to_discovery(tmp_path: Path) -> None:
    path = tmp_path / "environment.yaml"
    write_environment(path)
    kubeconfig = tmp_path / "kubeconfig"
    kubeconfig.write_text("private contents")
    args = parser().parse_args(
        [
            "create",
            "realm",
            "qe-example",
            "-e",
            str(path),
            "--kubeconfig",
            str(kubeconfig),
        ]
    )
    with ExitStack() as stack, patch("ai_grid_e2e.directory_access.find_targets") as find:
        find.return_value = []
        with pytest.raises(KeycloakError) as failure:
            resolve_target(args, stack)
        assert failure.value.field == "keycloak.target"
    assert find.call_args.args[0].clusters[0].kubeconfig == str(kubeconfig)
