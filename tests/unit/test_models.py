"""Offline deployment support for CPA-GIT-03 (P0/Auto/U-CPA), RHAI-19924.

These checks do not execute CPA-UI-09 (P1/Partial/OQ-9) or verify live inference.
"""

import copy
import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e.cli import main, parser
from ai_grid_e2e.errors import HttpStatusError, TransportError
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.models import (
    ModelOptions,
    apply_model,
    plan_model,
    plan_undeploy,
    quantity,
    require_default_image_capacity,
    undeploy_model,
)
from ai_grid_e2e.provider import Provider

URL = "https://provider.example.test"


class Catalog:
    def __init__(self):
        self.objects = {}
        self.requests = []
        self.drop_owner = False
        self.change_uri = False
        self.concurrent_edit = False
        self.referenced = False
        self.retain_deleted = False
        self.create_failure = None
        self.readback_failure = False
        self.eligible = ["inference-a", "inference-b"]

    def handle(self, request):
        assert request.headers["Authorization"] == "Bearer private-model-token"
        assert request.headers["Connect-Protocol-Version"] == "1"
        procedure = request.url.path.removeprefix("/ai_grid.v1.Models/")
        payload = json.loads(request.content)
        self.requests.append((procedure, payload))
        if procedure == "ListPlacementClusters":
            return httpx.Response(200, json={"clusters": self.eligible})
        if procedure == "Get":
            if self.readback_failure and any(p == "Create" for p, _ in self.requests):
                return httpx.Response(503, json={"code": "unavailable"})
            if payload["id"] not in self.objects:
                return httpx.Response(404, json={"code": "not_found"})
            return httpx.Response(200, json={"object": self.objects[payload["id"]]})
        if procedure == "Create":
            if self.create_failure == "transport":
                raise httpx.ReadTimeout("private transport details")
            if isinstance(self.create_failure, int):
                return httpx.Response(
                    self.create_failure,
                    json={"code": "unavailable", "message": "private backend details"},
                    headers={"x-request-id": "request-123"},
                )
            obj = copy.deepcopy(payload["object"])
            if obj["id"] in self.objects:
                return httpx.Response(409, json={"code": "already_exists"})
            if self.drop_owner:
                obj["metadata"]["annotations"] = {}
            if self.change_uri:
                obj["spec"]["model"]["uri"] = "hf://different/model"
            obj["spec"]["model"]["name"] = obj["id"]
            obj["metadata"]["version"] = 1
            obj["status"] = {"phase": "MODEL_PHASE_PENDING", "reason": "SavedToGit"}
            self.objects[obj["id"]] = obj
            if self.create_failure == "saved503":
                return httpx.Response(503, json={"code": "unavailable"})
            return httpx.Response(200, json={"object": obj})
        if procedure == "Delete":
            if self.referenced:
                return httpx.Response(400, json={"code": "failed_precondition"})
            obj = self.objects[payload["id"]]
            if self.concurrent_edit:
                obj["metadata"]["version"] += 1
            if payload["resourceVersion"] != obj["metadata"]["version"]:
                return httpx.Response(409, json={"code": "aborted"})
            if not self.retain_deleted:
                del self.objects[payload["id"]]
            return httpx.Response(200, json={})
        raise AssertionError("Unexpected model request")


@pytest.fixture
def catalog():
    backend = Catalog()
    with httpx.Client(base_url=URL, transport=httpx.MockTransport(backend.handle)) as http:
        yield backend, Provider(http, "private-model-token")


def options(**changes):
    return replace(
        ModelOptions(
            "qe-run-model",
            "hf://org/model",
            ("inference-a", "inference-b"),
            base_refs=("cpu-preset",),
        ),
        **changes,
    )


def test_preview_and_saved_readback_are_distinct_from_readiness(catalog):
    backend, provider = catalog
    plan = plan_model(provider, options())
    assert plan["status"] == "preview"
    assert not backend.objects
    assert [p for p, _ in backend.requests] == ["ListPlacementClusters", "Get"]
    result = apply_model(
        provider, options(requests=("cpu=1", "memory=2Gi"), limits=("memory=4Gi",))
    )
    assert result["status"] == "saved"
    assert result["catalog_verified"] is True
    assert result["deployment_verified"] is False
    assert "next_steps" not in result
    assert "submitted" in result["message"]
    obj = backend.objects["qe-run-model"]
    assert obj["metadata"]["annotations"]["ag-owner"].startswith("ag-model:")
    assert obj["spec"]["main"]["requests"] == {"cpu": "1", "memory": "2Gi"}
    assert obj["spec"]["placement"]["labelSelector"]["matchExpressions"] == [
        {"key": "name", "operator": "In", "values": ["inference-a", "inference-b"]}
    ]
    assert obj["spec"]["router"] == {"managedRoute": True, "scheduler": True}


def test_existing_model_is_never_overwritten_or_claimed(catalog):
    backend, provider = catalog
    backend.objects["qe-run-model"] = {"id": "qe-run-model"}
    with pytest.raises(KeycloakError, match="already exists"):
        apply_model(provider, options())
    assert not any(procedure == "Create" for procedure, _ in backend.requests)
    assert backend.objects["qe-run-model"] == {"id": "qe-run-model"}


@pytest.mark.parametrize("failure", [503, "transport", "saved503"])
def test_create_failure_reports_unconfirmed_submission_without_retry(catalog, failure):
    backend, provider = catalog
    backend.create_failure = failure
    with pytest.raises((HttpStatusError, TransportError)) as caught:
        apply_model(provider, options())
    assert "Submission is unconfirmed" in str(caught.value)
    assert "ag " not in str(caught.value)
    assert "before retrying" in str(caught.value)
    assert "private" not in str(caught.value)
    if failure == 503:
        assert caught.value.as_dict()["status_code"] == 503
        assert caught.value.as_dict()["product_code"] == "unavailable"
    assert [p for p, _ in backend.requests].count("Create") == 1
    assert [p for p, _ in backend.requests].count("Get") == 1
    assert ("qe-run-model" in backend.objects) == (failure == "saved503")


def test_explicit_create_rejection_retains_original_error(catalog):
    backend, provider = catalog
    backend.create_failure = 400
    with pytest.raises(HttpStatusError) as caught:
        apply_model(provider, options())
    assert caught.value.status_code == 400
    assert "Submission is unconfirmed" not in str(caught.value)
    assert [p for p, _ in backend.requests].count("Create") == 1


def test_readback_failure_reports_accepted_write_without_retry(catalog):
    backend, provider = catalog
    backend.readback_failure = True
    with pytest.raises(HttpStatusError, match="accepted creation.*catalog verification failed"):
        apply_model(provider, options())
    assert "qe-run-model" in backend.objects
    assert [p for p, _ in backend.requests].count("Create") == 1


def test_plain_submission_reports_verification_boundary(catalog, capsys):
    from ai_grid_e2e.cli_support import show

    show({**apply_model(catalog[1], options()), "kind": "model"}, "plain")
    output = capsys.readouterr().out
    assert "submitted" in output
    assert "readiness and inference have not been verified" in output
    assert "ag get" not in output  # Guidance belongs to CLI dispatch, not the renderer/library.


@pytest.mark.parametrize(
    "changes",
    [
        {"name": "Bad_Name"},
        {"uri": "file:///tmp/model"},
        {"uri": "hf://user:password@org/model"},
        {"uri": "s3://bucket/model?token=secret"},
        {"uri": "https://host/model#secret"},
        {"uri": "hf://"},
        {"clusters": ()},
        {"clusters": ("inference-a", "inference-a")},
        {"replicas": 100},
        {"replicas": -1},
        {"base_refs": ("bad preset",)},
        {"requests": ("cpu=2",), "limits": ("cpu=1000m",)},
        {"requests": ("nvidia.com/gpu=0.5",)},
        {"requests": ("memory=-2Gi",)},
        {"requests": ("memory=2Gi", "memory=4Gi")},
        {"requests": ("nvidia.com/gpu=1",), "limits": ("nvidia.com/gpu=2",)},
    ],
)
def test_invalid_settings_stop_before_network(catalog, changes):
    backend, provider = catalog
    with pytest.raises(KeycloakError):
        plan_model(provider, options(**changes))
    assert not backend.requests


def test_targets_must_be_currently_eligible(catalog):
    backend, provider = catalog
    with pytest.raises(KeycloakError, match="not eligible"):
        apply_model(provider, options(clusters=("hub",)))
    assert [p for p, _ in backend.requests] == ["ListPlacementClusters"]


def test_extended_requests_are_mirrored_to_limits():
    obj = options(requests=("nvidia.com/gpu=1",)).desired()
    assert obj["spec"]["main"]["limits"] == {"nvidia.com/gpu": "1"}
    assert quantity("1Gi") == quantity("1024Mi")
    assert quantity("1e3") == quantity("1k")


@pytest.mark.parametrize("failure", ["drop_owner", "change_uri"])
def test_failed_readback_reports_partial_save_without_rollback(catalog, failure):
    backend, provider = catalog
    setattr(backend, failure, True)
    with pytest.raises(KeycloakError, match="may have been saved"):
        apply_model(provider, options())
    assert "qe-run-model" in backend.objects
    assert [p for p, _ in backend.requests].count("Create") == 1


def install_cli(catalog, monkeypatch, tmp_path):
    backend, _ = catalog
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_PROVIDER_TOKEN", "private-model-token")
    original = httpx.Client
    monkeypatch.setattr(
        "ai_grid_e2e.connections.httpx.Client",
        lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(backend.handle)),
    )


def test_deploy_command_preview_apply_and_audit(catalog, monkeypatch, tmp_path, capsys):
    install_cli(catalog, monkeypatch, tmp_path)
    args = [
        "deploy",
        "model",
        "qe-run-model",
        "--provider-url",
        URL,
        "--uri",
        "hf://org/model",
        "--target-cluster",
        "inference-a",
        "--base-ref",
        "cpu-preset",
        "-o",
        "json",
    ]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "preview"
    assert not catalog[0].objects
    assert main([*args, "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "saved"
    records = [
        json.loads(line)
        for path in Path(".logs").glob("*.log")
        for line in path.read_text().splitlines()
    ]
    execution = [r for r in records if r["event"] == "execution"][-1]
    assert execution["replay_argv"][:3] == ["ag", "deploy", "model"]
    assert "--base-ref" in execution["replay_argv"]
    assert "private-model-token" not in json.dumps(records)


def test_interactive_plain_dynamic_clusters_and_dry_run(catalog, monkeypatch, tmp_path, capsys):
    install_cli(catalog, monkeypatch, tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter(["qe-run-model", "hf://org/model", "y", "n", "cpu-preset"])
    monkeypatch.setattr("builtins.input", lambda *_: next(answers))
    assert main(["deploy", "model", "--provider-url", URL, "-i", "--dry-run", "-o", "json"]) == 0
    captured = capsys.readouterr()
    assert "  - inference-a" in captured.err and "  - inference-b" in captured.err
    assert "1." not in captured.err
    assert json.loads(captured.out)["desired"]["spec"]["baseRefs"] == ["cpu-preset"]
    assert not catalog[0].objects


def test_image_cannot_be_mistaken_for_an_installed_preset(catalog):
    backend, provider = catalog
    with pytest.raises(KeycloakError, match="--image"):
        plan_model(provider, options(base_refs=("registry.redhat.io/rhaii/vllm-cpu-rhel9:latest",)))
    assert not backend.requests


def test_placement_change_reports_current_eligible_clusters(catalog):
    backend, provider = catalog
    backend.eligible = ["inference-b"]
    with pytest.raises(KeycloakError) as error:
        plan_model(provider, options(clusters=("inference-a",)))
    assert "Current eligible clusters: inference-b" in str(error.value)
    assert not backend.objects


def test_bad_uri_secrets_are_not_logged(catalog, monkeypatch, tmp_path, capsys):
    install_cli(catalog, monkeypatch, tmp_path)
    assert (
        main(
            [
                "deploy",
                "model",
                "qe-run-model",
                "--provider-url",
                URL,
                "--uri",
                "s3://user:private-pass@bucket/model?token=private-query",
                "--target-cluster",
                "inference-a",
            ]
        )
        == 1
    )
    capsys.readouterr()
    logs = "".join(p.read_text() for p in Path(".logs").glob("*.log"))
    assert "private-pass" not in logs and "private-query" not in logs


def test_provider_context_does_not_need_keycloak(monkeypatch, tmp_path):
    from ai_grid_e2e.model_cli import resolve_provider_target

    args = parser().parse_args(["deploy", "model", "test", "--context", "hub"])
    monkeypatch.chdir(tmp_path)
    selected = resolve_provider_target(args)
    assert selected.provider_context == "hub" and args.context == "hub"
    assert args.provider_context is None


def test_interactive_blank_preset_is_refused_without_gpu_check(
    catalog, monkeypatch, tmp_path, capsys
):
    install_cli(catalog, monkeypatch, tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter(["", "n"])
    monkeypatch.setattr("builtins.input", lambda *_: next(answers))
    assert (
        main(
            [
                "deploy",
                "model",
                "qe-run-model",
                "--provider-url",
                URL,
                "--uri",
                "hf://org/model",
                "--target-cluster",
                "inference-a",
                "-i",
                "-o",
                "json",
            ]
        )
        == 1
    )
    assert "hub context" in capsys.readouterr().err
    assert not catalog[0].objects


def managed_clusters(monkeypatch, allocatable):
    calls = []

    def fake_oc(arguments, context=None, kubeconfig=None, **_):
        calls.append((arguments, context))
        name = arguments[2]
        return json.dumps({"status": {"allocatable": allocatable[name]}})

    monkeypatch.setattr("ai_grid_e2e.models.oc", fake_oc)
    return calls


def test_default_image_is_refused_on_clusters_without_gpus(monkeypatch):
    calls = managed_clusters(
        monkeypatch,
        {"inference-a": {"cpu": "64", "nvidia.com/gpu": "2"}, "inference-b": {"cpu": "64"}},
    )
    with pytest.raises(KeycloakError, match="no allocatable nvidia.com/gpu: inference-b\\."):
        require_default_image_capacity(
            options(clusters=("inference-a", "inference-b"), base_refs=()), "hub"
        )
    assert [c[0][:3] for c in calls] == [
        ["get", "managedcluster", "inference-a"],
        ["get", "managedcluster", "inference-b"],
    ]
    assert all(context == "hub" for _, context in calls)


def test_default_image_is_allowed_on_gpu_clusters(monkeypatch):
    managed_clusters(monkeypatch, {"inference-a": {"nvidia.com/gpu": "1"}})
    require_default_image_capacity(options(clusters=("inference-a",), base_refs=()), "hub")


@pytest.mark.parametrize("changes", [{"base_refs": ("cpu-preset",)}, {"image": "quay.io/x/y:1"}])
def test_preset_or_image_skips_the_gpu_check(monkeypatch, changes):
    calls = managed_clusters(monkeypatch, {})
    require_default_image_capacity(options(**{"base_refs": (), **changes}), None)
    assert not calls


def test_default_image_without_hub_context_is_refused(monkeypatch):
    calls = managed_clusters(monkeypatch, {})
    with pytest.raises(KeycloakError, match="--provider-context"):
        require_default_image_capacity(options(base_refs=()), None)
    assert not calls


def test_undeploy_preview_and_versioned_delete_without_healthy_cluster_requirement(catalog):
    backend, provider = catalog
    apply_model(provider, options())
    backend.eligible = []
    backend.requests.clear()
    assert plan_undeploy(provider, "qe-run-model")["actions"]
    assert [p for p, _ in backend.requests] == ["Get"]
    result = undeploy_model(provider, "qe-run-model", expected_version=1)
    assert result["status"] == "catalog-entry-absent"
    assert ("Delete", {"id": "qe-run-model", "resourceVersion": 1}) in backend.requests
    assert not backend.objects
    backend.requests.clear()
    assert undeploy_model(provider, "qe-run-model")["completed_actions"] == []
    assert [p for p, _ in backend.requests] == ["Get"]


def test_undeploy_unmanaged_requires_deliberate_selection(catalog):
    backend, provider = catalog
    apply_model(provider, options())
    backend.objects["qe-run-model"]["metadata"]["annotations"] = {}
    with pytest.raises(KeycloakError, match="ownership"):
        undeploy_model(provider, "qe-run-model")
    assert "qe-run-model" in backend.objects
    assert (
        undeploy_model(provider, "qe-run-model", allow_unmanaged=True)["status"]
        == "catalog-entry-absent"
    )


@pytest.mark.parametrize("version", [None, 0, -1, True, "1"])
def test_undeploy_requires_valid_version_even_when_unmanaged(catalog, version):
    backend, provider = catalog
    apply_model(provider, options())
    backend.objects["qe-run-model"]["metadata"]["version"] = version
    with pytest.raises(KeycloakError, match="unlocked deletion"):
        undeploy_model(provider, "qe-run-model", allow_unmanaged=True)
    assert not any(p == "Delete" for p, _ in backend.requests)


def test_undeploy_detects_changes_since_preview(catalog):
    backend, provider = catalog
    apply_model(provider, options())
    backend.objects["qe-run-model"]["metadata"]["version"] = 2
    with pytest.raises(KeycloakError, match="changed after preview"):
        undeploy_model(provider, "qe-run-model", expected_version=1)
    assert not any(p == "Delete" for p, _ in backend.requests)


@pytest.mark.parametrize("failure,status", [("concurrent_edit", 409), ("referenced", 400)])
def test_undeploy_preserves_backend_guards_without_retries(catalog, failure, status):
    backend, provider = catalog
    apply_model(provider, options())
    setattr(backend, failure, True)
    with pytest.raises(KeycloakError, match=f"HTTP {status}"):
        undeploy_model(provider, "qe-run-model")
    assert "qe-run-model" in backend.objects
    assert [p for p, _ in backend.requests].count("Delete") == 1


def test_undeploy_does_not_claim_cleanup_when_catalog_entry_remains(catalog):
    backend, provider = catalog
    apply_model(provider, options())
    backend.retain_deleted = True
    with pytest.raises(KeycloakError, match="catalog entry remains"):
        undeploy_model(provider, "qe-run-model")


def test_cli_undeploy_requires_exact_confirmation_and_audits_without_replay_consent(
    catalog, monkeypatch, tmp_path, capsys
):
    backend, provider = catalog
    apply_model(provider, options())
    install_cli(catalog, monkeypatch, tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    command = ["undeploy", "model", "qe-run-model", "--provider-url", URL, "-o", "json"]
    assert main(command) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "preview"
    assert main([*command, "--apply"]) == 1
    assert "confirmation" in capsys.readouterr().err
    assert main([*command, "--apply", "--confirm-model", "wrong"]) == 1
    capsys.readouterr()
    assert not any(p == "Delete" for p, _ in backend.requests)
    assert main([*command, "--apply", "--confirm-model", "qe-run-model"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "catalog-entry-absent"
    records = [
        json.loads(line)
        for path in Path(".logs").glob("*.log")
        for line in path.read_text().splitlines()
    ]
    execution = [r for r in records if r["event"] == "execution"][-1]
    assert execution["replay_argv"][:3] == ["ag", "undeploy", "model"]
    assert "--confirm-model" not in execution["replay_argv"]
    assert "--uri" not in execution["replay_argv"]
    assert any(r["event"] == "deletion_confirmation" and r["accepted"] for r in records)


def test_interactive_undeploy_prompts_for_name_and_exact_confirmation(
    catalog, monkeypatch, tmp_path, capsys
):
    backend, provider = catalog
    apply_model(provider, options())
    install_cli(catalog, monkeypatch, tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter(["qe-run-model", "qe-run-model"])
    monkeypatch.setattr("builtins.input", lambda *_: next(answers))
    assert main(["undeploy", "model", "--provider-url", URL, "-i", "-o", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "catalog-entry-absent"
    assert not backend.objects


def test_interactive_undeploy_dry_run_never_requests_consent(
    catalog, monkeypatch, tmp_path, capsys
):
    backend, provider = catalog
    apply_model(provider, options())
    install_cli(catalog, monkeypatch, tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("Unexpected confirmation"))
    assert (
        main(
            [
                "undeploy",
                "model",
                "qe-run-model",
                "--provider-url",
                URL,
                "-i",
                "--dry-run",
                "-o",
                "json",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["status"] == "preview"
    assert not any(p == "Delete" for p, _ in backend.requests)


def test_absent_cli_target_cannot_delete_a_model_created_after_preview(
    catalog, monkeypatch, tmp_path, capsys
):
    backend, provider = catalog
    install_cli(catalog, monkeypatch, tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    original = plan_undeploy

    def preview_then_create(*args, **kwargs):
        summary = original(*args, **kwargs)
        apply_model(provider, options())
        return summary

    monkeypatch.setattr("ai_grid_e2e.models.plan_undeploy", preview_then_create)
    args = ["undeploy", "model", "qe-run-model", "--provider-url", URL, "--apply", "-o", "json"]
    assert main([*args, "--ignore-not-found"]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == "not-found"
    assert "qe-run-model" in backend.objects
    assert not any(p == "Delete" for p, _ in backend.requests)
    del backend.objects["qe-run-model"]
    assert main(args) == 1
    assert 'model "qe-run-model" not found' in capsys.readouterr().err
    assert "qe-run-model" in backend.objects
    assert not any(p == "Delete" for p, _ in backend.requests)
