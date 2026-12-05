"""Offline utility checks supporting T-UI-02 (P0/Auto)/RHAI-19932.

Personas U-T-A1 and U-T-B1; also useful for U-TA-A. These are support-code
checks, not product UI acceptance or an assertion of live tenant isolation.
"""

import json
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import httpx
import pytest

from ai_grid_e2e import connections, tenant_auth, tenant_model_cli
from ai_grid_e2e.audit import Audit, active, safe_argv
from ai_grid_e2e.cli import parser, run
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.tenant import TenantAPI, TenantAuthenticationError

ORIGIN = "https://tenant.example.test"
MODEL = {
    "id": "qe-model",
    "ready": True,
    "url": ORIGIN + "/models/qe-model",
    "subscriptions": [{"name": "qe-standard"}],
}


@pytest.fixture
def api():
    state = {"models": [MODEL.copy()], "calls": [], "status": 200}

    def handle(request):
        state["calls"].append(request)
        if request.url.path.endswith("/me"):
            return httpx.Response(200, json={"sub": "tenant-admin-id"})
        assert request.url.path == "/maas-api/v1/models"
        return httpx.Response(state["status"], json={"object": "list", "data": state["models"]})

    with httpx.Client(
        transport=httpx.MockTransport(handle), headers={"Authorization": "Bearer tenant-user-token"}
    ) as http:
        client = TenantAPI(http, ORIGIN)
        client.authenticate()
        yield client, state


def invoke(monkeypatch, tmp_path, api, *arguments, terminal=False):
    client, _ = api
    seen = []

    @contextmanager
    def connection(config, *, interactive):
        seen.append(interactive)
        yield client

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tenant_model_cli, "user_connection", connection)
    monkeypatch.setattr("sys.stdin.isatty", lambda: terminal)
    code = run([*arguments, "--tenant-url", ORIGIN])
    return code, seen


@pytest.mark.parametrize("verb", ["get", "list"])
@pytest.mark.parametrize("kind", ["models", "model"])
def test_get_models_is_read_only(monkeypatch, tmp_path, api, capsys, verb, kind):
    code, _ = invoke(monkeypatch, tmp_path, api, verb, kind)
    assert code == 0
    text = capsys.readouterr().out
    assert "qe-model" in text and "qe-standard" in text
    assert "yes" in text
    assert all(request.method == "GET" for request in api[1]["calls"])
    assert api[1]["calls"][-1].headers["Authorization"] == "Bearer tenant-user-token"
    assert not any(name.startswith("x-maas-") for name in api[1]["calls"][-1].headers)
    assert not (tmp_path / ".state").exists()
    assert not (tmp_path / ".secrets").exists()


def test_json_output_preserves_server_fields(monkeypatch, tmp_path, api, capsys):
    api[1]["models"].append({**MODEL, "id": "not-ready", "ready": False})
    code, _ = invoke(monkeypatch, tmp_path, api, "get", "models", "-o", "json")
    assert code == 0
    assert json.loads(capsys.readouterr().out) == api[1]["models"]


def test_empty_list_is_explicit(monkeypatch, tmp_path, api, capsys):
    api[1]["models"] = []
    code, _ = invoke(monkeypatch, tmp_path, api, "get", "models")
    assert code == 0
    captured = capsys.readouterr()
    assert captured.out == "" and "No resources found." in captured.err


def test_not_ready_is_shown_without_claiming_readiness(monkeypatch, tmp_path, api, capsys):
    api[1]["models"] = [{"id": "qe-model", "ready": False}]
    assert invoke(monkeypatch, tmp_path, api, "get", "models")[0] == 0
    output = capsys.readouterr().out
    assert "qe-model" in output and "no" in output


def test_exact_model_lookup_and_unavailable_model(monkeypatch, tmp_path, api, capsys):
    assert invoke(monkeypatch, tmp_path, api, "get", "model", "qe-model")[0] == 0
    assert invoke(monkeypatch, tmp_path, api, "get", "model", "other-company-model")[0] == 1
    assert "not available to the signed-in user" in capsys.readouterr().err


def test_permission_denied_is_not_an_empty_success(monkeypatch, tmp_path, api, capsys):
    api[1]["status"] = 403
    assert invoke(monkeypatch, tmp_path, api, "get", "models")[0] == 1
    assert "HTTP 403" in capsys.readouterr().err


@pytest.mark.parametrize("terminal", [False, True])
def test_default_is_automated_regardless_of_terminal(monkeypatch, tmp_path, api, terminal):
    code, seen = invoke(monkeypatch, tmp_path, api, "get", "models", terminal=terminal)
    assert code == 0
    assert seen == [False]


def test_default_never_prompts_in_terminal(monkeypatch, tmp_path, api):
    code, seen = invoke(monkeypatch, tmp_path, api, "get", "models", terminal=True)
    assert code == 0 and seen == [False]


def test_explicit_interactive_requires_terminal(monkeypatch, tmp_path, api):
    code, seen = invoke(monkeypatch, tmp_path, api, "get", "models", "--interactive")
    assert code == 1 and not seen


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {},
        {"data": "models"},
        {"data": [None]},
        {"data": [{"id": ""}]},
        {"data": [{"id": 12}]},
        {"data": [], "has_more": True},
    ],
)
def test_invalid_model_response_is_not_empty_success(payload):
    http = Mock()
    http.request.return_value = httpx.Response(200, content=json.dumps(payload))
    with pytest.raises(KeycloakError, match="invalid or incomplete"):
        TenantAPI(http, ORIGIN).models()


def test_portal_models_use_the_browser_genai_endpoint_and_normalize_fields():
    http = Mock()
    native = {
        "model_id": "qe-model",
        "model_name": "qe-model",
        "model_source_type": "maas",
        "status": "Running",
        "endpoints": ["external:" + MODEL["url"]],
        "serving_runtime": "vllm",
        "subscriptions": MODEL["subscriptions"],
    }
    http.fetch.return_value = SimpleNamespace(status=200, json=lambda: {"data": [native]})
    assert TenantAPI(http, ORIGIN, portal=True).models() == [
        {**native, **MODEL, "owned_by": "vllm"}
    ]
    assert http.fetch.call_args.args[0] == (
        ORIGIN + "/maas-portal/gen-ai/api/v1/aaa/models?sources=maas"
    )
    assert http.fetch.call_args.kwargs["method"] == "GET"


@pytest.mark.parametrize("status,ready", [("Running", True), ("Stop", False), ("Unknown", None)])
def test_portal_model_readiness_is_not_invented(status, ready):
    http = Mock()
    http.fetch.return_value = SimpleNamespace(
        status=200,
        json=lambda: {
            "data": [
                {
                    "model_id": "qe-model",
                    "model_source_type": "maas",
                    "status": status,
                    "endpoints": [],
                }
            ]
        },
    )
    model = TenantAPI(http, ORIGIN, portal=True).models("qe-model")[0]
    assert model["ready"] is ready
    assert model["url"] is None


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"object": "list", "data": []},
        [None],
        [{"model_id": "", "model_source_type": "maas", "status": "Running"}],
        [{"model_id": "qe-model", "model_source_type": "namespace", "status": "Running"}],
        [{"model_id": "qe-model", "model_source_type": "maas", "status": "Mystery"}],
        [
            {
                "model_id": "qe-model",
                "model_source_type": "maas",
                "status": "Running",
                "endpoints": "url",
            }
        ],
    ],
)
def test_portal_invalid_or_wrong_source_models_are_errors(payload):
    http = Mock()
    http.fetch.return_value = SimpleNamespace(status=200, json=lambda: {"data": payload})
    with pytest.raises(KeycloakError, match="invalid or incomplete"):
        TenantAPI(http, ORIGIN, portal=True).models()


def test_portal_model_failure_never_falls_back_to_legacy_endpoint():
    http = Mock()
    http.fetch.return_value = SimpleNamespace(status=502, json=lambda: {"error": {"code": "502"}})
    with pytest.raises(KeycloakError, match="HTTP 502"):
        TenantAPI(http, ORIGIN, portal=True).models()
    assert http.fetch.call_count == 1


def test_backend_duplicates_are_not_hidden(api):
    api[1]["models"] = [MODEL, MODEL.copy()]
    assert len(api[0].models()) == 2


def test_models_for_two_sessions_are_independent():
    def handle(request):
        assert request.method == "GET"
        user = request.headers["Authorization"].split()[-1]
        return httpx.Response(200, json={"object": "list", "data": [{"id": user + "-model"}]})

    with httpx.Client(
        transport=httpx.MockTransport(handle), headers={"Authorization": "Bearer alice"}
    ) as alice_http:
        with httpx.Client(
            transport=httpx.MockTransport(handle), headers={"Authorization": "Bearer bob"}
        ) as bob_http:
            alice = TenantAPI(alice_http, ORIGIN)
            bob = TenantAPI(bob_http, ORIGIN)
            assert alice.models() == [{"id": "alice-model"}]
            assert bob.models() == [{"id": "bob-model"}]
            assert alice.models() == [{"id": "alice-model"}]


@pytest.mark.parametrize("token", ["expired-user-token", ""])
def test_rejected_or_missing_token_can_signin_before_action(monkeypatch, token):
    monkeypatch.setenv("TENANT_USER_TOKEN", token)
    http = MagicMock()
    http.__enter__.return_value = http
    http.request.return_value = httpx.Response(401, json={})
    monkeypatch.setattr(connections.httpx, "Client", lambda **kwargs: http)
    runtime = MagicMock()
    request = runtime.chromium.launch.return_value.new_context.return_value.request
    request.fetch.return_value = SimpleNamespace(
        status=200, json=lambda: {"data": {"sub": "alice"}}
    )
    manager = MagicMock()
    manager.__enter__.return_value = runtime
    monkeypatch.setattr(
        "ai_grid_e2e.browser_login.load_playwright",
        lambda: SimpleNamespace(sync_playwright=lambda: manager),
    )
    monkeypatch.setattr("builtins.input", Mock(side_effect=AssertionError("No Enter prompt")))
    with tenant_auth.user_connection(
        {"url": ORIGIN, "user_token_env": "TENANT_USER_TOKEN", "ephemeral": True},
        interactive=True,
        sign_in=True,
    ) as client:
        assert client.identity["sub"] == "alice" and client.portal


def test_rejected_token_never_opens_browser_unattended(monkeypatch):
    monkeypatch.setenv("TENANT_USER_TOKEN", "expired-user-token")
    http = MagicMock()
    http.__enter__.return_value = http
    http.request.return_value = httpx.Response(401, json={})
    monkeypatch.setattr(connections.httpx, "Client", lambda **kwargs: http)
    loader = Mock(side_effect=AssertionError("No browser in unattended mode"))
    monkeypatch.setattr("ai_grid_e2e.browser_login.load_playwright", loader)
    with pytest.raises(TenantAuthenticationError):
        with tenant_auth.user_connection(
            {"url": ORIGIN, "user_token_env": "TENANT_USER_TOKEN"}, interactive=False
        ):
            pytest.fail("Rejected token must not produce a usable connection")
    loader.assert_not_called()


def test_auth_expiry_during_operation_is_not_retried(monkeypatch):
    monkeypatch.setenv("TENANT_USER_TOKEN", "valid-user-token")
    http = MagicMock()
    http.__enter__.return_value = http
    http.request.side_effect = [
        httpx.Response(200, json={"sub": "alice"}),
        httpx.Response(401, json={}),
    ]
    monkeypatch.setattr(connections.httpx, "Client", lambda **kwargs: http)
    loader = Mock(side_effect=AssertionError("No login retry after action started"))
    monkeypatch.setattr("ai_grid_e2e.browser_login.load_playwright", loader)
    with pytest.raises(TenantAuthenticationError):
        with tenant_auth.user_connection(
            {"url": ORIGIN, "user_token_env": "TENANT_USER_TOKEN", "ephemeral": True},
            interactive=True,
        ) as client:
            client.request("POST", "/api-keys", {"name": "qe-test"})
    assert http.request.call_count == 2
    loader.assert_not_called()


def test_model_audit_records_count_not_response_body(monkeypatch, tmp_path, api):
    monkeypatch.setenv("AG_AUDIT_DIR", str(tmp_path / "logs"))
    api[1]["models"][0]["modelDetails"] = {"description": "body-not-for-audit"}
    audit = Audit()
    token = active.set(audit)
    try:
        assert invoke(monkeypatch, tmp_path, api, "get", "models", "--insecure")[0] == 0
    finally:
        active.reset(token)
        audit.close()
    logs = audit.path.read_text()
    assert "tenant_models_listed" in logs and "body-not-for-audit" not in logs
    assert "Bearer tenant-user-token" not in logs
    assert "replay_command" in logs


def test_model_id_in_audit_replay_can_contain_namespace():
    args = ["get", "model", "namespace/model"]
    assert safe_argv(args) == ["ag", *args]
    assert parser().parse_args(["get", "models"]).kind == "tenant-models"
