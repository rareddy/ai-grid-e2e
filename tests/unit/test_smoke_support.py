"""Offline framework safeguards; these do not establish live Grid acceptance."""

import json

import httpx
import pytest
import yaml

from ai_grid_e2e.errors import AgError, ConfigError
from ai_grid_e2e.responses import ApiResponse
from ai_grid_e2e.tenant import TenantAPI
from ai_grid_e2e.testing import assertions as check
from ai_grid_e2e.testing.config import TenantSmokeConfig
from ai_grid_e2e.testing.resources import OwnedTestKey, query_model
from ai_grid_e2e.testing.steps import step

GATEWAY = "https://tenant.example.test"
SECRET = "sk-oai-private-smoke-key"


@pytest.fixture
def smoke_api(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    state = {"keys": {}, "calls": [], "lose_response": False, "reject_readback": False}

    def handle(request):
        path = request.url.path.removeprefix("/maas-api/v1")
        state["calls"].append((request.method, path))
        if path == "/me":
            return httpx.Response(200, json={"sub": "tenant-subject"})
        if path == "/api-keys/search":
            return httpx.Response(200, json={"data": list(state["keys"].values())})
        if path == "/api-keys" and request.method == "POST":
            body = json.loads(request.content)
            state["keys"]["new-key"] = {**body, "id": "new-key", "status": "active"}
            if state["lose_response"]:
                raise httpx.ReadTimeout("Lost creation response", request=request)
            return httpx.Response(201, json={"id": "new-key", "key": SECRET})
        if path.startswith("/api-keys/"):
            key = state["keys"].get(path.rsplit("/", 1)[1])
            if key is None:
                return httpx.Response(404)
            if request.method == "DELETE":
                key["status"] = "revoked"
            if state["reject_readback"]:
                state["reject_readback"] = False
                return httpx.Response(503)
            return httpx.Response(200, json=key)
        if request.url.path == "/v1/chat/completions":
            assert request.headers["authorization"] == "Bearer " + SECRET
            return httpx.Response(200, json={"choices": [{"message": {"content": "Hello"}}]})
        raise AssertionError("Unexpected mock endpoint")

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        api = TenantAPI(http, GATEWAY)
        api.authenticate()
        yield api, http, state


def test_existing_functions_create_infer_and_revoke_only_run_key(smoke_api):
    api, http, state = smoke_api
    state["keys"]["other-key"] = {
        "id": "other-key",
        "name": "unrelated",
        "subscription": "other",
        "status": "active",
    }
    owned = OwnedTestKey(api, "smoke-unique-run", "qe-standard")
    key = owned.create()
    try:
        check.active_key(api.key(key.id), name=key.name, subscription="qe-standard")
        check.successful_chat(*query_model(http, GATEWAY + "/v1/chat/completions", key, "M1"))
        assert key.secret_file.stat().st_mode & 0o777 == 0o600
        assert key.secret_file.parent.stat().st_mode & 0o777 == 0o700
        assert SECRET not in (owned.directory / "run.json").read_text()
        assert SECRET not in owned.inventory.path.read_text()
        assert SECRET not in repr(key)
    finally:
        owned.cleanup()
    assert state["keys"]["new-key"]["status"] == "revoked"
    assert state["keys"]["other-key"]["status"] == "active"
    assert not key.secret_file.exists()
    assert json.loads((owned.directory / "run.json").read_text())["status"] == "revoked"
    assert sum(method == "DELETE" for method, _ in state["calls"]) == 1
    assert state["calls"].count(("POST", "/v1/chat/completions")) == 1


def test_key_readback_failure_still_has_cleanup_ownership(smoke_api):
    api, _, state = smoke_api
    owned = OwnedTestKey(api, "smoke-readback-failed", "qe-standard")
    state["reject_readback"] = True
    with pytest.raises(AgError):
        owned.create()
    owned.cleanup()
    assert state["keys"]["new-key"]["status"] == "revoked"
    assert not owned.secret_file.exists()


def test_lost_create_response_recovers_only_exact_new_run_metadata(smoke_api):
    api, _, state = smoke_api
    owned = OwnedTestKey(api, "smoke-lost-response", "qe-standard")
    state["lose_response"] = True
    with pytest.raises(AgError):
        owned.create()
    owned.cleanup()
    assert state["keys"]["new-key"]["status"] == "revoked"
    assert state["calls"].count(("POST", "/api-keys")) == 1


def test_uncertain_create_without_ownership_proof_is_not_deleted(smoke_api):
    api, _, state = smoke_api
    owned = OwnedTestKey(api, "smoke-uncertain", "qe-standard")
    state["lose_response"] = True
    with pytest.raises(AgError):
        owned.create()
    state["keys"]["new-key"].pop("description")
    with pytest.raises(AgError, match="cleanup is unconfirmed"):
        owned.cleanup()
    assert not any(method == "DELETE" for method, _ in state["calls"])
    assert json.loads((owned.directory / "run.json").read_text())["status"] == "cleanup-required"


def test_existing_same_name_key_is_never_adopted(smoke_api):
    api, _, state = smoke_api
    owned = OwnedTestKey(api, "smoke-collision", "qe-standard")
    state["keys"]["existing"] = {
        "id": "existing",
        "name": owned.name,
        "subscription": owned.subscription,
        "description": owned.description,
        "status": "active",
    }
    with pytest.raises(AgError, match="already exists"):
        owned.create()
    owned.cleanup()
    assert not any(method == "DELETE" for method, _ in state["calls"])


def test_changed_key_is_not_deleted_and_private_secret_is_retained(smoke_api):
    api, _, state = smoke_api
    owned = OwnedTestKey(api, "smoke-edited", "qe-standard")
    key = owned.create()
    state["keys"][key.id]["subscription"] = "unrelated-subscription"
    with pytest.raises(AgError, match="cleanup is unconfirmed"):
        owned.cleanup()
    assert not any(method == "DELETE" for method, _ in state["calls"])
    assert key.secret_file.exists()


def write_config(tmp_path):
    environment = {
        "apiVersion": "ai-grid.io/v1alpha1",
        "kind": "Config",
        "current-context": "grid",
        "contexts": [
            {
                "name": "grid",
                "context": {
                    "clusters": ["hub", "ingress"],
                    "tenant": {
                        "url": GATEWAY,
                        "login-origin": "https://keycloak.example.test",
                        "identities": {
                            "alice": {
                                "username": "alice@qe.test",
                                "password-env": "QE_SMOKE_PASSWORD",
                                "login-idp": "qe-company",
                            }
                        },
                    },
                },
            }
        ],
    }
    (tmp_path / "grid.yaml").write_text(yaml.safe_dump(environment))
    scenario = {
        "environment": "grid.yaml",
        "identity": "alice",
        "expected-subject": "tenant-subject",
        "model": "qe-model",
        "subscription": "qe-standard",
    }
    path = tmp_path / "smoke.yaml"
    path.write_text(yaml.safe_dump(scenario))
    return path


def test_config_reuses_shared_defaults_without_copying_password(tmp_path, monkeypatch):
    path = write_config(tmp_path)
    monkeypatch.setenv("QE_SMOKE_PASSWORD", "never-copy-this-password")
    config = TenantSmokeConfig.load(path)
    target = config.connection_settings()
    assert config.environment == tmp_path / "grid.yaml"
    assert target["url"] == GATEWAY
    assert target["ephemeral"] is True
    assert target["username"] == "alice@qe.test"
    assert target["login_idp"] == "qe-company"
    assert target["password_env"] == "QE_SMOKE_PASSWORD"
    assert "never-copy-this-password" not in repr(target)
    assert "never-copy-this-password" not in path.read_text()


def test_config_missing_password_blocks_before_connection(tmp_path, monkeypatch):
    monkeypatch.delenv("QE_SMOKE_PASSWORD", raising=False)
    with pytest.raises(ConfigError, match="password environment variable"):
        TenantSmokeConfig.load(write_config(tmp_path)).connection_settings()


def test_scenario_rejects_literal_credentials(tmp_path):
    path = write_config(tmp_path)
    value = yaml.safe_load(path.read_text())
    value["password"] = "must-not-be-accepted"
    path.write_text(yaml.safe_dump(value))
    with pytest.raises(ConfigError) as error:
        TenantSmokeConfig.load(path)
    assert "must-not-be-accepted" not in str(error.value)


@pytest.mark.parametrize("choices", [[], None, [None], [{}], [{"message": {"content": " "}}]])
def test_chat_assertion_rejects_unusable_choices(choices):
    with pytest.raises(check.SmokeAssertionError):
        check.successful_chat([{"choices": choices}], [ApiResponse(200, {}, None)])


def test_ready_duplicate_and_identity_boundaries():
    with pytest.raises(check.SmokeAssertionError, match="subject differs"):
        check.tenant_identity({"sub": "another-user"}, "tenant-subject")
    with pytest.raises(check.SmokeAssertionError, match="exactly one"):
        check.available_model([{"id": "M1"}, {"id": "M1"}], "M1")
    with pytest.raises(check.SmokeAssertionError, match="ready"):
        check.available_model([{"id": "M1", "ready": False}], "M1")
    with pytest.raises(check.SmokeAssertionError, match="eligible"):
        check.eligible_subscription([], "qe-standard")


def test_raw_browser_errors_are_not_in_reports():
    with pytest.raises(AgError) as error, step("Browser action"):
        raise RuntimeError("fill(password-value) https://sso.test?code=private-oauth-code")
    assert str(error.value) == "Browser action: Details omitted; inspect this step."
