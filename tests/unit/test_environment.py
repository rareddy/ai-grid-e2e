import json
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from ai_grid_e2e.cli import parser
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.directory_cli import resolve_target
from ai_grid_e2e.environment import Cluster, Environment, cluster_access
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


@pytest.mark.parametrize(
    "setting",
    [{"token-env": "T"}, {"username": "a", "password-env": "P"}, {"kubeconfig": "/other"}],
)
def test_cluster_login_settings_are_refused(tmp_path: Path, setting: dict) -> None:
    path = tmp_path / "local.yaml"
    write_environment(path, server="https://api.test", **setting)
    with pytest.raises(KeycloakError, match="log in to the context separately"):
        Environment.load(path)


def test_only_listed_contexts_are_reachable(tmp_path: Path) -> None:
    environment = Environment([Cluster("hub", "hub", "hub-ctx", api_server="https://api.test")])
    environment.kubeconfig = str(tmp_path / "kubeconfig")
    with patch("ai_grid_e2e.environment.oc", return_value="https://api.test\nfalse") as oc:
        with pytest.raises(KeycloakError, match="not listed"):
            environment.access(context="other-ctx")
        with pytest.raises(KeycloakError, match="needs an environment file"):
            cluster_access(None, "hub-ctx")
        oc.assert_not_called()
        access = cluster_access(environment, "hub-ctx")
        assert environment.access(name="hub") is access  # verified once per run
    assert oc.call_count == 1
    assert access.flags() == ["--context", "hub-ctx", "--kubeconfig", environment.kubeconfig]


@pytest.mark.parametrize("view", ["https://elsewhere.test\nfalse", "https://api.test\ntrue", ""])
def test_context_must_match_server_and_keep_tls(view: str) -> None:
    environment = Environment([Cluster("hub", "hub", "hub", api_server="https://api.test")])
    with patch("ai_grid_e2e.environment.oc", return_value=view):
        with pytest.raises(KeycloakError):
            environment.access(context="hub")


def test_keycloak_can_be_found_on_any_of_multiple_ingress_clusters(listed_contexts) -> None:
    environment = Environment(
        [
            Cluster("hub", "hub", "hub"),
            Cluster("ingress-1", "ingress", "ingress-1"),
            Cluster("ingress-2", "ingress", "ingress-2"),
            Cluster("inference", "inference", "inference"),
        ]
    )
    scanned = []

    def oc(args, access):
        scanned.append(access.context)
        routes = (
            []
            if access.context != "ingress-2"
            else [
                {
                    "metadata": {"name": "company-keycloak", "namespace": "identity"},
                    "spec": {"host": "keycloak.test", "tls": {"termination": "edge"}},
                }
            ]
        )
        return json.dumps({"items": routes})

    with patch("ai_grid_e2e.keycloak.target.oc", side_effect=oc):
        targets = find_targets(environment)
    assert scanned == ["hub", "ingress-1", "ingress-2", "inference"]
    assert targets[0].access.name == "ingress-2"
    assert targets[0].namespace == "identity"


def test_incomplete_cluster_scan_does_not_claim_unique_placement(listed_contexts) -> None:
    environment = Environment([Cluster("hub", "hub", "hub")])
    with patch("ai_grid_e2e.keycloak.target.oc", side_effect=KeycloakError("login expired")):
        with pytest.raises(KeycloakError, match="Cannot complete"):
            find_targets(environment)


def test_environment_drives_target_and_namespace_without_questions(
    tmp_path: Path, listed_contexts
) -> None:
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
        patch("ai_grid_e2e.keycloak.target.oc", return_value=json.dumps(routes)),
        patch("builtins.input", side_effect=AssertionError("Must not prompt")),
    ):
        args = invocation(args)
        resolve_target(args)
    assert args.context == "hub"
    assert args.namespace == "identity"
    assert args.url == "https://keycloak.test"


def test_ambiguous_keycloak_placement_needs_selection(tmp_path: Path, listed_contexts) -> None:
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
    with patch("ai_grid_e2e.keycloak.target.oc", return_value=json.dumps(routes)):
        with pytest.raises(KeycloakError, match="Multiple Keycloak"):
            resolve_target(args)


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
    with patch("ai_grid_e2e.directory_access.find_targets") as find:
        find.return_value = []
        with pytest.raises(KeycloakError) as failure:
            resolve_target(args)
        assert failure.value.field == "keycloak.target"
    assert find.call_args.args[0].kubeconfig == str(kubeconfig.resolve())
