"""Offline subscription support for TA-01/RHAI-17179 (P0/Partial, U-TA-A).

Supports T-UI-03/RHAI-17180 (P0/Auto, U-T-A1) prerequisites. These checks are
not execution of product UI cases or proof of live organization isolation.
"""

import copy
import json
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from ai_grid_e2e import tenant_subscription_cli
from ai_grid_e2e.audit import Audit, active
from ai_grid_e2e.cli import parser, run
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.tenant import TenantAPI

ORIGIN = "https://tenant.example.test"
SUBSCRIPTION = {
    "subscription_id_header": "qe-standard",
    "subscription_description": "private-backend-description",
    "display_name": "Standard plan",
    "organization_id": "org-a",
    "priority": 10,
    "roles": ["owner", "admin"],
    "owner": {"groups": [{"name": "ai-grid-users"}]},
    "model_refs": [
        {"name": "qe-model", "token_rate_limits": [{"limit": 1000, "window": "1m"}]},
        {"name": "qe-unlimited", "unlimited": True},
        {"name": "qe-unknown"},
    ],
}


@pytest.fixture
def api():
    state = {"data": [copy.deepcopy(SUBSCRIPTION)], "status": 200, "calls": []}

    def handle(request):
        state["calls"].append(request)
        if request.url.path.endswith("/me"):
            return httpx.Response(200, json={"sub": "tenant-admin"})
        assert request.url.path == "/maas-api/v1/subscriptions"
        return httpx.Response(state["status"], json=state["data"])

    with httpx.Client(
        transport=httpx.MockTransport(handle), headers={"Authorization": "Bearer user-token"}
    ) as http:
        client = TenantAPI(http, ORIGIN)
        client.authenticate()
        yield client, state


def invoke(monkeypatch, tmp_path, api, *arguments, terminal=False):
    client, _ = api
    calls = []

    @contextmanager
    def connect(config, *, interactive):
        calls.append((config, interactive))
        yield client

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tenant_subscription_cli, "user_connection", connect)
    monkeypatch.setattr("sys.stdin.isatty", lambda: terminal)
    code = run([*arguments, "--tenant-url", ORIGIN])
    return code, calls


@pytest.mark.parametrize("verb", ["get", "list"])
@pytest.mark.parametrize("kind", ["subscriptions", "subscription"])
def test_list_is_read_only_and_shows_models_and_limits(
    monkeypatch, tmp_path, api, capsys, verb, kind
):
    code, connections = invoke(monkeypatch, tmp_path, api, verb, kind)
    assert code == 0 and connections[0][1] is False
    text = capsys.readouterr().out
    for value in (
        "qe-standard",
        "ai-grid-users",
        "org-a",
        "qe-model: 1000/1m",
        "qe-unlimited: unlimited",
        "qe-unknown: not returned",
    ):
        assert value in text
    assert all(request.method == "GET" for request in api[1]["calls"])
    assert not any(key.lower().startswith("x-maas-") for key in api[1]["calls"][-1].headers)
    assert not (tmp_path / ".state").exists()
    assert not (tmp_path / ".secrets").exists()


def test_json_preserves_complete_backend_inventory(monkeypatch, tmp_path, api, capsys):
    assert invoke(monkeypatch, tmp_path, api, "get", "subscriptions", "-o", "json")[0] == 0
    assert json.loads(capsys.readouterr().out) == [SUBSCRIPTION]


def test_exact_lookup_uses_identifier_and_does_not_query_an_admin_endpoint(
    monkeypatch, tmp_path, api, capsys
):
    assert invoke(monkeypatch, tmp_path, api, "get", "subscription", "qe-standard")[0] == 0
    assert api[1]["calls"][-1].url.path == "/maas-api/v1/subscriptions"
    assert invoke(monkeypatch, tmp_path, api, "get", "subscription", "Standard plan")[0] == 1
    assert "not available to the signed-in user" in capsys.readouterr().err


@pytest.mark.parametrize("output", ["text", "json"])
def test_empty_success_is_explicit(monkeypatch, tmp_path, api, capsys, output):
    api[1]["data"] = []
    assert invoke(monkeypatch, tmp_path, api, "get", "subscriptions", "-o", output)[0] == 0
    captured = capsys.readouterr()
    if output == "json":
        assert json.loads(captured.out) == []
    else:
        assert captured.out == "" and "No resources found." in captured.err


@pytest.mark.parametrize("status", [401, 403, 404, 500])
def test_errors_are_not_empty_success(monkeypatch, tmp_path, api, capsys, status):
    api[1]["status"] = status
    assert invoke(monkeypatch, tmp_path, api, "get", "subscriptions")[0] == 1
    captured = capsys.readouterr()
    assert "No administered subscriptions available" not in captured.out
    assert captured.err.startswith("Error:")


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        {"data": [], "has_more": True},
        [None],
        [{"subscription_id_header": ""}],
        [{"subscription_id_header": 42}],
        [{"subscription_id_header": "s", "model_refs": None}],
        [{"subscription_id_header": "s", "roles": "admin"}],
        [{"subscription_id_header": "s", "model_refs": [{}]}],
        [
            {
                "subscription_id_header": "s",
                "model_refs": [
                    {"name": "model", "token_rate_limits": [{"limit": "100", "window": "1m"}]}
                ],
            }
        ],
    ],
)
def test_invalid_inventory_is_rejected(body):
    http = Mock()
    http.request.return_value = httpx.Response(200, content=json.dumps(body))
    with pytest.raises(KeycloakError, match="invalid or incomplete|invalid subscription"):
        TenantAPI(http, ORIGIN).subscriptions()


def test_portal_bff_unwraps_the_same_inventory():
    http = Mock()
    http.fetch.return_value = SimpleNamespace(status=200, json=lambda: {"data": [SUBSCRIPTION]})
    assert TenantAPI(http, ORIGIN, portal=True).subscriptions() == [SUBSCRIPTION]
    assert http.fetch.call_args.args[0] == ORIGIN + "/maas-portal/maas/api/v1/subscriptions"


def test_duplicate_rows_are_preserved(api):
    api[1]["data"] = [copy.deepcopy(SUBSCRIPTION), copy.deepcopy(SUBSCRIPTION)]
    assert len(api[0].subscriptions()) == 2


@pytest.mark.parametrize("terminal", [False, True])
def test_automation_is_default_even_in_terminal(monkeypatch, tmp_path, api, terminal):
    code, connections = invoke(
        monkeypatch, tmp_path, api, "get", "subscriptions", terminal=terminal
    )
    assert code == 0 and connections[0][1] is False


def test_interactive_requires_terminal(monkeypatch, tmp_path, api):
    code, connections = invoke(monkeypatch, tmp_path, api, "get", "subscriptions", "-i")
    assert code == 1 and not connections


def test_audit_retains_session_and_replay_but_not_backend_body(monkeypatch, tmp_path, api):
    monkeypatch.setenv("AG_AUDIT_DIR", str(tmp_path / "logs"))
    audit = Audit()
    context = active.set(audit)
    try:
        assert (
            invoke(
                monkeypatch,
                tmp_path,
                api,
                "get",
                "subscriptions",
                "--session",
                "alice",
                "--insecure",
            )[0]
            == 0
        )
    finally:
        active.reset(context)
        audit.close()
    logs = audit.path.read_text()
    assert "private-backend-description" not in logs and "Bearer user-token" not in logs
    events = [json.loads(line) for line in logs.splitlines()]
    assert any(event["event"] == "tenant_subscriptions_listed" for event in events)
    replay = next(event["replay_argv"] for event in events if event["event"] == "execution")
    assert replay[:3] == ["ag", "get", "subscriptions"]
    assert replay[replay.index("--session") + 1] == "alice"
    assert "--insecure" in replay and "--interactive" not in replay
    assert parser().parse_args(["get", "subscriptions"]).kind == "tenant-subscriptions"


def test_administration_inventory_includes_admin_only_and_excludes_owner_only(api):
    api[1]["data"] += [
        {"subscription_id_header": "admin-only", "roles": ["admin"], "model_refs": []},
        {"subscription_id_header": "owner-only", "roles": ["owner"], "model_refs": []},
    ]
    assert [item["subscription_id_header"] for item in api[0].subscriptions(administered=True)] == [
        "qe-standard",
        "admin-only",
    ]
    with pytest.raises(KeycloakError, match="not available"):
        api[0].subscriptions("owner-only", administered=True)
    assert len(api[0].subscriptions()) == 3


PORTAL_SUBSCRIPTION = {
    "name": "qe-standard",
    "namespace": "models-as-a-service",
    "owner": {"groups": [{"name": "ai-grid-users"}]},
    "modelRefs": [
        {"name": "qe-model", "tokenRateLimits": [{"limit": 1000, "window": "1m"}]},
        {"name": "qe-unknown", "tokenRateLimits": None},
    ],
    "tokenMetadata": {"organizationId": "org-a"},
}


def test_browser_admin_inventory_uses_admin_endpoint_and_its_native_schema(capsys):
    http = Mock()
    http.fetch.return_value = SimpleNamespace(
        status=200, json=lambda: {"data": [PORTAL_SUBSCRIPTION]}
    )
    api = TenantAPI(http, ORIGIN, portal=True)
    items = api.subscriptions("qe-standard", administered=True)
    assert items == [PORTAL_SUBSCRIPTION]
    assert http.fetch.call_args.args[0] == ORIGIN + "/maas-portal/maas/api/v1/admin-subscriptions"
    tenant_subscription_cli.print_subscriptions(items, "text")
    output = capsys.readouterr().out
    for value in (
        "qe-standard",
        "org-a",
        "ai-grid-users",
        "qe-model: 1000/1m",
        "qe-unknown: not returned",
    ):
        assert value in output
    tenant_subscription_cli.print_subscriptions(items, "json")
    assert json.loads(capsys.readouterr().out) == [PORTAL_SUBSCRIPTION]


@pytest.mark.parametrize("status", [403, 404, 503])
def test_unavailable_admin_endpoint_never_falls_back_to_personal_or_platform_lists(status):
    http = Mock()
    http.fetch.return_value = SimpleNamespace(status=status, json=lambda: {"data": []})
    with pytest.raises(KeycloakError):
        TenantAPI(http, ORIGIN, portal=True).subscriptions(administered=True)
    http.fetch.assert_called_once()
    assert http.fetch.call_args.args[0].endswith("/admin-subscriptions")
