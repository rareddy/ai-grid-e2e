"""Offline utility contracts for TA-01/RHAI-17179, CPA-GIT-03/RHAI-19924,
CPA-GIT-11/RHAI-19921 and TA-05/RHAI-19927 (OQ-3/OQ-4 unresolved).
These are support-code checks, not live acceptance or UI coverage.
"""

import copy
import json
from contextlib import contextmanager
from unittest.mock import Mock

import httpx
import pytest

from ai_grid_e2e import connections, key_catalog_cli
from ai_grid_e2e.audit import replay, safe_argv
from ai_grid_e2e.cli import main, parser
from ai_grid_e2e.directory_cli import patch_user
from ai_grid_e2e.inference import chat, endpoint_url
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.patching import prepare, verify_patch
from ai_grid_e2e.resource_cli import check_model_placement, cluster_guard
from ai_grid_e2e.tenant import TenantAPI


@pytest.mark.parametrize("resource", ["model", "subscription", "organization", "cluster", "user"])
def test_patch_automation_defaults(resource):
    args = parser().parse_args(["patch", resource, "qe-example", "-p", "{}"])
    assert not args.interactive and not args.apply and not args.dry_run
    assert args.type == "merge"


def test_merge_preserves_siblings_and_ownership_and_replaces_arrays():
    current = {
        "id": "s",
        "metadata": {"version": 3, "annotations": {"owner": "receipt"}},
        "spec": {"owner": {"users": ["alice"], "groups": ["old"]}, "organization": {"id": "org"}},
    }
    before = copy.deepcopy(current)
    merged, mask = prepare("Subscriptions", current, {"spec": {"owner": {"groups": ["new"]}}})
    assert mask == "spec.owner"
    assert merged["spec"]["owner"] == {"users": ["alice"], "groups": ["new"]}
    assert merged["metadata"] == before["metadata"]
    assert merged["spec"]["organization"] == {"id": "org"}
    assert current == before


@pytest.mark.parametrize(
    "patch",
    [
        {"id": "other"},
        {"status": {}},
        {"metadata": {"version": 5}},
        {"spec": {"organization": None}},
    ],
)
def test_patch_cannot_retarget_or_modify_unapproved_fields(patch):
    with pytest.raises(KeycloakError):
        prepare("Subscriptions", {"metadata": {"version": 3}}, patch)


def test_unversioned_updates_fail_and_wrong_readback_fails():
    with pytest.raises(KeycloakError, match="version"):
        prepare("Models", {}, {"spec": {"replicas": 2}})
    with pytest.raises(KeycloakError, match="differ"):
        verify_patch({"spec": {"replicas": 2}}, {"spec": {"replicas": 1}}, "spec.replicas")


@pytest.fixture
def updates(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_PROVIDER_TOKEN", "provider-private-token")
    state = {
        "object": {
            "id": "qe-model",
            "metadata": {"version": 1},
            "spec": {"replicas": 1, "model": {"uri": "hf://org/model"}},
        },
        "calls": [],
        "conflict": False,
        "drop": False,
        "members": [],
        "member_status": 200,
    }

    def handle(request):
        payload = json.loads(request.content)
        state["calls"].append((request.url.path, payload))
        assert request.headers["Authorization"] == "Bearer provider-private-token"
        if request.url.path.endswith("Tenants/List"):
            return httpx.Response(
                200,
                json={
                    "items": [{"id": "org-id", "metadata": {"name": "qe-company"}}],
                    "size": 1,
                    "total": 1,
                },
            )
        if request.url.path.endswith("Tenants/ListMembers"):
            if state["member_status"] != 200:
                return httpx.Response(state["member_status"], json={"code": "not_found"})
            batch = state["members"][payload["offset"] : payload["offset"] + payload["limit"]]
            return httpx.Response(
                200, json={"items": batch, "size": len(batch), "total": len(state["members"])}
            )
        if request.url.path.endswith("/Update"):
            assert payload["lock"] is True and payload["object"]["metadata"]["version"] == 1
            assert payload["updateMask"] == "spec.replicas"
            if state["conflict"]:
                return httpx.Response(409, json={"code": "aborted"})
            if not state["drop"]:
                state["object"] = payload["object"]
                state["object"]["metadata"]["version"] = 2
        return httpx.Response(200, json={"object": state["object"]})

    client = httpx.Client
    monkeypatch.setattr(
        connections.httpx,
        "Client",
        lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs),
    )
    return state


def patch_model(*flags):
    return main(
        [
            "patch",
            "model",
            "qe-model",
            "-p",
            '{"spec":{"replicas":2}}',
            "--provider-url",
            "https://provider.example.test",
            *flags,
        ]
    )


def test_provider_preview_apply_and_dry_run(updates, capsys):
    assert patch_model() == 0
    assert all(not path.endswith("/Update") for path, _ in updates["calls"])
    with pytest.raises(SystemExit) as error:
        patch_model("--apply", "--dry-run")
    assert error.value.code == 2


def test_provider_apply_locks_and_reads_back(updates):
    assert patch_model("--apply") == 0
    assert [p.rsplit("/", 1)[1] for p, _ in updates["calls"]] == ["Get", "Get", "Update", "Get"]


def test_direct_python_patch_locks_verifies_and_rejects_stale_preview(updates):
    from ai_grid_e2e.provider_access import ProviderOverrides, open_provider
    from ai_grid_e2e.provider_resources import patch_resource

    with open_provider(None, ProviderOverrides(url="https://provider.example.test")) as provider:
        result = patch_resource(
            provider, "Models", "qe-model", {"spec": {"replicas": 2}}, expected_version=1
        )
        assert result["status"] == "saved" and result["version"] == 2
        with pytest.raises(KeycloakError, match="changed after preview"):
            patch_resource(
                provider, "Models", "qe-model", {"spec": {"replicas": 3}}, expected_version=1
            )
    writes = [body for path, body in updates["calls"] if path.endswith("/Update")]
    assert len(writes) == 1 and writes[0]["lock"] is True


@pytest.mark.parametrize("failure", ["conflict", "drop"])
def test_provider_update_failure_is_not_retried_or_reported_saved(updates, capsys, failure):
    updates[failure] = True
    assert patch_model("--apply") == 1
    assert '"status": "saved"' not in capsys.readouterr().out
    assert len([p for p, _ in updates["calls"] if p.endswith("/Update")]) == 1


def test_cluster_hub_dependency_and_last_ingress_guards():
    provider = Mock()
    provider.items.return_value = []
    hub = {"id": "local-cluster", "metadata": {"labels": {}}}
    with pytest.raises(KeycloakError, match="hub"):
        cluster_guard(provider, hub, hub)
    cluster = {"id": "test-ingress", "metadata": {"labels": {"ai-grid/role": "ingress"}}}
    updated = {"metadata": {"labels": {}}}
    with pytest.raises(KeycloakError, match="last"):
        cluster_guard(provider, cluster, updated)
    provider.items.return_value = [{"id": "model"}]
    with pytest.raises(KeycloakError, match="model placement"):
        cluster_guard(provider, cluster, updated)


def test_secret_patch_and_inference_payloads_are_redacted_from_argv():
    raw = safe_argv(
        [
            "patch",
            "model",
            "qe-model",
            "-p",
            '{"password":"sensitive"}',
            "--patch-file",
            ".state/patch.json",
        ]
    )
    assert "sensitive" not in str(raw) and ".state/patch.json" in raw
    assert "secret-value" not in str(safe_argv(["query", "model", "--api-key", "secret-value"]))


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.test/model",
        "http://grid.test/model",
        "https://grid.test/model?token=x",
        "https://u:p@grid.test/model",
    ],
)
def test_inference_does_not_send_key_to_untrusted_endpoint(url):
    with pytest.raises(KeycloakError):
        endpoint_url("https://grid.test", url)


def test_inference_json_and_stream_and_billing_auth():
    def handle(request):
        assert request.headers["Authorization"] == "Bearer private-api-key"
        body = json.loads(request.content)
        if body.get("stream"):
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n',
            )
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        for streaming in (False, True):
            result = list(
                chat(
                    http,
                    "https://grid.test/model/v1/chat/completions",
                    "private-api-key",
                    {"stream": streaming},
                )
            )
            assert len(result) == 1 and "choices" in result[0]


@pytest.mark.parametrize(
    "status,body",
    [
        (302, ""),
        (403, "private-denial"),
        (200, 'data: {"choices":[]}\n\n'),
        (200, 'data: {"error":"private-error"}\n\n'),
    ],
)
def test_inference_failures_are_sanitized_and_partial_stream_fails(status, body):
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                status, text=body, headers={"content-type": "text/event-stream"}
            )
        )
    ) as http:
        with pytest.raises(KeycloakError) as error:
            list(
                chat(http, "https://grid.test/v1/chat/completions", "private-key", {"stream": True})
            )
        assert "private-" not in str(error.value)


def test_key_inventory_allowlists_metadata_and_uses_only_tenant(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    api = Mock()
    api.identity = {"sub": "alice"}
    api.keys.return_value = [
        {
            "id": "key-id",
            "name": "qe-key",
            "status": "active",
            "key": "NEVER-PRINT",
            "hash": "NEVER-PRINT",
        }
    ]

    @contextmanager
    def connection(*args, **kwargs):
        yield api

    monkeypatch.setattr(key_catalog_cli, "user_connection", connection)
    assert main(["list", "api-keys", "--tenant-url", "https://grid.test"]) == 0
    assert "NEVER-PRINT" not in capsys.readouterr().out


@pytest.mark.parametrize("page", [{"data": "bad"}, {"data": [{}]}, {"data": [], "has_more": "yes"}])
def test_key_inventory_rejects_malformed_pages(page):
    api = TenantAPI(Mock(), "https://grid.test")
    api.request = Mock(return_value=page)
    with pytest.raises(KeycloakError):
        api.keys()


@pytest.mark.parametrize("realm", ["saas", "master", "main"])
def test_user_patches_protect_system_realms_before_requests(realm):
    kc = Mock()
    with pytest.raises(KeycloakError, match="protected"):
        patch_user(kc, realm, "bob", {"enabled": False}, apply=True)
    kc.api.assert_not_called()


def test_user_patch_replaces_groups_broker_roles_and_enabled_state(monkeypatch):
    from ai_grid_e2e import directory_cli

    user = {"id": "u", "username": "bob", "enabled": True, "attributes": {"owner": ["keep"]}}
    state = {
        "user": user,
        "groups": [{"id": "old", "name": "old"}],
        "roles": [{"id": "r-users", "name": "users"}, {"id": "r-other", "name": "unrelated"}],
        "writes": [],
    }
    monkeypatch.setattr(directory_cli, "find_user", lambda *_: copy.deepcopy(user))
    monkeypatch.setattr(
        directory_cli, "group_definitions", lambda *_: {"new": {"id": "new", "name": "new"}}
    )
    monkeypatch.setattr(
        directory_cli,
        "client_roles",
        lambda *_: {
            "users": {"id": "r-users", "name": "users"},
            "admins": {"id": "r-admins", "name": "admins"},
        },
    )

    def api(path, method="GET", payload=None):
        if method != "GET":
            state["writes"].append((path, method))
        if path.endswith("?clientId=saas-broker"):
            return [{"id": "broker"}]
        if "/role-mappings/" in path:
            if method == "DELETE":
                state["roles"] = [r for r in state["roles"] if r not in payload]
            elif method == "POST":
                state["roles"].extend(payload)
            return copy.deepcopy(state["roles"])
        if "/groups/" in path:
            group_id = path.rsplit("/", 1)[1]
            if method == "DELETE":
                state["groups"] = [g for g in state["groups"] if g["id"] != group_id]
            else:
                state["groups"].append({"id": group_id, "name": group_id})
            return None
        if method == "PUT":
            state["user"] = copy.deepcopy(payload)
        return copy.deepcopy(state["user"])

    kc = Mock()
    kc.api.side_effect = api
    kc.all.side_effect = lambda _: copy.deepcopy(state["groups"])
    patch = {"enabled": False, "groups": ["new"], "roles": ["admins"]}
    assert patch_user(kc, "qe-company", "bob", patch, apply=False)["status"] == "preview"
    assert not state["writes"]
    assert patch_user(kc, "qe-company", "bob", patch, apply=True)["status"] == "saved"
    assert state["user"]["enabled"] is False
    assert state["user"]["attributes"] == {"owner": ["keep"]}
    assert state["groups"] == [{"id": "new", "name": "new"}]
    assert {r["name"] for r in state["roles"]} == {"admins", "unrelated"}
    before = len(state["writes"])
    patch_user(kc, "qe-company", "bob", patch, apply=True)
    assert len(state["writes"]) == before


def test_cluster_replay_requires_fresh_confirmation():
    result = replay(
        [
            "patch",
            "cluster",
            "qe-inf",
            "--patch-file",
            ".state/p.json",
            "--apply",
            "--confirm-cluster=qe-inf",
        ],
        omit_confirmations=True,
    )
    assert "--confirm-cluster" not in result["replay_argv"]
    assert result["replay_argv"].count("qe-inf") == 1


def test_model_placement_rejects_hub_and_unbounded_selectors():
    provider = Mock()
    provider.call.return_value = {"clusters": ["qe-inference"]}
    with pytest.raises(KeycloakError, match="nonempty"):
        check_model_placement(provider, {"spec": {"placement": {}}})
    placement = {
        "spec": {
            "placement": {
                "labelSelector": {
                    "matchExpressions": [
                        {"key": "name", "operator": "In", "values": ["local-cluster"]}
                    ]
                }
            }
        }
    }
    with pytest.raises(KeycloakError, match="not eligible"):
        check_model_placement(provider, placement)
    placement["spec"]["placement"]["labelSelector"]["matchExpressions"][0]["values"] = [
        "qe-inference"
    ]
    check_model_placement(provider, placement)


@pytest.mark.parametrize("count", [0, 205])
def test_organization_member_pages_are_complete_and_filtered(updates, capsys, count):
    updates["members"] = [
        {"id": str(i), "username": f"user-{i}", "credentials": "NEVER"} for i in range(count)
    ]
    assert (
        main(
            [
                "list",
                "organization-members",
                "qe-company",
                "--provider-url",
                "https://provider.example.test",
                "-o",
                "json",
            ]
        )
        == 0
    )
    result = capsys.readouterr().out
    assert len(json.loads(result)) == count and "NEVER" not in result


def test_membership_contract_unavailable_has_no_privileged_fallback(updates, capsys):
    updates["member_status"] = 404
    assert (
        main(
            [
                "list",
                "organization-members",
                "qe-company",
                "--provider-url",
                "https://provider.example.test",
            ]
        )
        == 1
    )
    assert "deployed console/backend" in capsys.readouterr().err
    assert len(updates["calls"]) == 2


def test_query_with_endpoint_uses_only_api_key_and_excludes_payloads_from_audit(
    monkeypatch,
    tmp_path,
    capsys,
):

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("QE_API_KEY", "private-inference-api-key")
    request_file = tmp_path / "chat.json"
    request_file.write_text(
        json.dumps({"messages": [{"role": "user", "content": "private-prompt"}]})
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("Explicit endpoint inference must not use SSO or provider credentials")

    monkeypatch.setattr("ai_grid_e2e.tenant_auth.user_connection", forbidden)
    monkeypatch.setattr("ai_grid_e2e.tenant_auth.settings", forbidden)
    calls = []

    def handle(request):
        assert request.headers["authorization"] == "Bearer private-inference-api-key"
        assert request.url.path == "/models/qe-model/v1/chat/completions"
        assert json.loads(request.content)["model"] == "qe-model"
        calls.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "private-answer"}}]})

    client = httpx.Client
    monkeypatch.setattr(
        connections.httpx,
        "Client",
        lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs),
    )
    assert (
        main(
            [
                "query",
                "qe-model",
                "--tenant-url",
                "https://grid.test",
                "--endpoint",
                "https://grid.test/models/qe-model",
                "--api-key-env",
                "QE_API_KEY",
                "--request-file",
                str(request_file),
            ]
        )
        == 0
    )
    assert len(calls) == 1 and "private-answer" in capsys.readouterr().out
    audit = next((tmp_path / ".logs").glob("*.log")).read_text()
    assert all(
        secret not in audit
        for secret in ("private-prompt", "private-answer", "private-inference-api-key")
    )
