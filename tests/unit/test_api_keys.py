"""Offline utility safeguards for T-UI-03 / RHAI-17180 and TA-01 / RHAI-17179.

These checks cover support code, not live portal/inference acceptance.
"""

import builtins
import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from ai_grid_e2e import api_key_cli, connections, tenant_auth
from ai_grid_e2e.api_keys import TenantAPI, key_receipts, mint
from ai_grid_e2e.audit import Audit, active, safe_argv
from ai_grid_e2e.cli import parser, run
from ai_grid_e2e.cluster_discovery import ClusterAccess
from ai_grid_e2e.environment import Environment
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.tenant_auth import settings, user_connection

ORIGIN = "https://tenant.example.test"
KEY_SECRET = "sk-oai-one-time-private-secret"
SUB = "company-subscription"
KEY = {
    "id": "key-id",
    "name": "qe-key",
    "username": "alice",
    "subscription": SUB,
    "status": "active",
}


@pytest.fixture
def tenant():
    state = {"keys": [], "calls": [], "subject": "alice-id", "maximum": 90}

    def handle(request):
        path = request.url.path.removeprefix("/maas-api/v1")
        body = json.loads(request.content) if request.content else None
        state["calls"].append((request.method, path, body, dict(request.headers)))
        if path == "/me":
            data = {"sub": state["subject"], "iss": "https://sso.example.test/realms/saas"}
        elif path == "/subscriptions":
            data = [{"subscription_id_header": SUB}]
        elif path == "/api-keys/config":
            data = {"max_expiration_days": state["maximum"]}
        elif path == "/api-keys/search":
            data = {"data": state["keys"], "has_more": False}
        elif path == "/api-keys" and request.method == "POST":
            state["keys"] = [KEY.copy()]
            data = {"id": KEY["id"], "key": KEY_SECRET}
        elif path == "/api-keys/key-id":
            if not state["keys"]:
                return httpx.Response(404)
            if request.method == "DELETE":
                state["keys"][0]["status"] = "revoked"
            data = state["keys"][0]
        else:
            raise AssertionError((request.method, path))
        return httpx.Response(200, json=data)

    with httpx.Client(
        transport=httpx.MockTransport(handle), headers={"Authorization": "Bearer user-sso-token"}
    ) as http:
        api = TenantAPI(http, ORIGIN)
        api.authenticate()
        yield api, state


def invoke(monkeypatch, tmp_path, tenant, *arguments):
    api, _ = tenant

    @contextmanager
    def connection(*args, **kwargs):
        yield api

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(api_key_cli, "user_connection", connection)
    return run([*arguments, "--tenant-url", ORIGIN])


def test_create_and_revoke_as_same_user(monkeypatch, tmp_path, tenant, capsys):
    api, state = tenant
    assert (
        invoke(
            monkeypatch,
            tmp_path,
            tenant,
            "create",
            "api-key",
            "qe-key",
            "--subscription",
            SUB,
            "--apply",
        )
        == 0
    )
    secret = tmp_path / ".secrets/qe-key.key"
    assert secret.read_text() == KEY_SECRET + "\n"
    assert secret.stat().st_mode & 0o777 == 0o600
    assert secret.parent.stat().st_mode & 0o777 == 0o700
    assert KEY_SECRET not in capsys.readouterr().out
    create = next(call for call in state["calls"] if call[:2] == ("POST", "/api-keys"))
    assert create[2] == {
        "name": "qe-key",
        "subscription": SUB,
        "expiresIn": "30d",
        "description": "",
    }
    assert create[3]["authorization"] == "Bearer user-sso-token"
    assert not any(name.startswith("x-maas-") for name in create[3])
    assert (
        invoke(
            monkeypatch,
            tmp_path,
            tenant,
            "remove",
            "api-key",
            "key-id",
            "--apply",
            "--confirm-api-key",
            "key-id",
        )
        == 0
    )
    assert state["keys"][0]["status"] == "revoked"
    assert secret.exists()  # Revocation retains local evidence; it does not delete arbitrary files.
    assert (
        invoke(
            monkeypatch,
            tmp_path,
            tenant,
            "remove",
            "api-key",
            "key-id",
            "--apply",
            "--confirm-api-key",
            "key-id",
        )
        == 0
    )
    assert len([call for call in state["calls"] if call[0] == "DELETE"]) == 1


def test_preview_never_mints(monkeypatch, tmp_path, tenant):
    assert (
        invoke(monkeypatch, tmp_path, tenant, "create", "api-key", "qe-key", "--subscription", SUB)
        == 0
    )
    assert not tenant[1]["keys"]
    assert not (tmp_path / ".secrets").exists()


def test_rerun_does_not_mint_duplicate(monkeypatch, tmp_path, tenant):
    arguments = ("create", "api-key", "qe-key", "--subscription", SUB, "--apply")
    assert invoke(monkeypatch, tmp_path, tenant, *arguments) == 0
    assert invoke(monkeypatch, tmp_path, tenant, *arguments) == 0
    assert len([call for call in tenant[1]["calls"] if call[:2] == ("POST", "/api-keys")]) == 1


@pytest.mark.parametrize("confirmation", [[], ["--confirm-api-key", "wrong-id"]])
def test_revocation_needs_exact_confirmation(monkeypatch, tmp_path, tenant, confirmation):
    assert (
        invoke(
            monkeypatch,
            tmp_path,
            tenant,
            "create",
            "api-key",
            "qe-key",
            "--subscription",
            SUB,
            "--apply",
        )
        == 0
    )
    assert (
        invoke(
            monkeypatch, tmp_path, tenant, "remove", "api-key", "key-id", "--apply", *confirmation
        )
        == 1
    )
    assert tenant[1]["keys"][0]["status"] == "active"


def test_different_user_cannot_revoke_owned_key(monkeypatch, tmp_path, tenant):
    assert (
        invoke(
            monkeypatch,
            tmp_path,
            tenant,
            "create",
            "api-key",
            "qe-key",
            "--subscription",
            SUB,
            "--apply",
        )
        == 0
    )
    tenant[0].identity["sub"] = "bob-id"
    assert (
        invoke(
            monkeypatch,
            tmp_path,
            tenant,
            "remove",
            "api-key",
            "key-id",
            "--apply",
            "--confirm-api-key",
            "key-id",
        )
        == 1
    )
    assert tenant[1]["keys"][0]["status"] == "active"


@pytest.mark.parametrize("verb", ["create", "remove"])
def test_unmanaged_keys_are_protected(monkeypatch, tmp_path, tenant, verb):
    tenant[1]["keys"] = [KEY.copy()]
    extra = ["--subscription", SUB] if verb == "create" else ["--confirm-api-key", "key-id"]
    assert invoke(monkeypatch, tmp_path, tenant, verb, "api-key", "qe-key", "--apply", *extra) == 1
    assert tenant[1]["keys"][0]["status"] == "active"


@pytest.mark.parametrize(
    "extra",
    [["--expires-in", "91d"], ["--expires-in", "0d"], ["--subscription", "other-org-subscription"]],
)
def test_invalid_subscription_or_duration_never_mints(monkeypatch, tmp_path, tenant, extra):
    assert (
        invoke(
            monkeypatch,
            tmp_path,
            tenant,
            "create",
            "api-key",
            "qe-key",
            "--subscription",
            SUB,
            "--apply",
            *extra,
        )
        == 1
    )
    assert not tenant[1]["keys"]


def test_secret_file_collision_stops_before_mint(monkeypatch, tmp_path, tenant, capsys):
    directory = tmp_path / "private"
    directory.mkdir(mode=0o700)
    output = directory / "existing.key"
    output.write_text("previous secret")
    assert (
        invoke(
            monkeypatch,
            tmp_path,
            tenant,
            "create",
            "api-key",
            "qe-key",
            "--subscription",
            SUB,
            "--secret-file",
            str(output),
            "--apply",
        )
        == 1
    )
    assert not tenant[1]["keys"]
    assert output.read_text() == "previous secret"
    error = capsys.readouterr().err
    assert "already exists" in error and str(output) in error
    assert "new --secret-file" in error
    assert "previous secret" not in error


@pytest.mark.parametrize("apply", [False, True])
def test_explicit_secret_overwrite_is_previewed_and_audited(
    monkeypatch, tmp_path, tenant, capsys, apply
):
    output = tmp_path / ".secrets/qe-key.key"
    output.parent.mkdir(mode=0o700)
    output.write_text("previous secret")
    output.chmod(0o600)
    monkeypatch.setenv("AG_AUDIT_DIR", str(tmp_path / ".logs"))
    audit = Audit()
    context = active.set(audit)
    try:
        assert (
            invoke(
                monkeypatch,
                tmp_path,
                tenant,
                "create",
                "api-key",
                "qe-key",
                "--subscription",
                SUB,
                "--overwrite-secret-file",
                "-o",
                "json",
                *(["--apply"] if apply else []),
            )
            == 0
        )
    finally:
        active.reset(context)
        audit.close()
    result = json.loads(capsys.readouterr().out)
    assert output.read_text() == (KEY_SECRET + "\n" if apply else "previous secret")
    assert output.stat().st_mode & 0o777 == 0o600
    assert len(tenant[1]["keys"]) == (1 if apply else 0)
    if not apply:
        assert result["overwrite_secret_file"] is True
        assert result["secret_file"] == str(output)
    assert not list(output.parent.glob("*.pending"))
    events = [
        json.loads(line)
        for path in (tmp_path / ".logs").glob("*.log")
        for line in path.read_text().splitlines()
    ]
    replay = [e for e in events if e["event"] == "execution"][-1]["replay_argv"]
    assert "--overwrite-secret-file" in replay
    assert KEY_SECRET not in json.dumps(events) and "previous secret" not in json.dumps(events)


def test_overwrite_does_not_rotate_or_rewrite_existing_active_key(monkeypatch, tmp_path, tenant):
    arguments = ("create", "api-key", "qe-key", "--subscription", SUB, "--apply")
    assert invoke(monkeypatch, tmp_path, tenant, *arguments) == 0
    output = tmp_path / ".secrets/qe-key.key"
    before = output.stat()
    assert invoke(monkeypatch, tmp_path, tenant, *arguments, "--overwrite-secret-file") == 0
    assert output.stat().st_ino == before.st_ino
    assert output.read_text() == KEY_SECRET + "\n"
    assert len([c for c in tenant[1]["calls"] if c[:2] == ("POST", "/api-keys")]) == 1


@pytest.mark.parametrize("failure", ["request", "malformed"])
def test_failed_key_creation_preserves_previous_secret(tmp_path, tenant, monkeypatch, failure):
    api, _ = tenant
    inventory = key_receipts(api, tmp_path / "state")
    output = tmp_path / "private/key"
    output.parent.mkdir(mode=0o700)
    output.write_text("previous secret")
    output.chmod(0o600)
    if failure == "request":
        monkeypatch.setattr(api, "request", Mock(side_effect=KeycloakError("Request rejected")))
    else:
        monkeypatch.setattr(api, "request", Mock(return_value={"id": "key-id", "key": ""}))
    with pytest.raises(KeycloakError):
        mint(
            api,
            inventory,
            {"name": "qe-key", "subscription": SUB},
            output,
            overwrite_secret_file=True,
        )
    assert output.read_text() == "previous secret"
    assert not list(output.parent.glob("*.pending"))


@pytest.mark.parametrize("change", ["replace-failure", "concurrent-change"])
def test_replacement_failure_retains_new_secret_and_receipt(tmp_path, tenant, monkeypatch, change):
    api, state = tenant
    inventory = key_receipts(api, tmp_path / "state")
    output = tmp_path / "private/key"
    output.parent.mkdir(mode=0o700)
    output.write_text("previous secret")
    output.chmod(0o600)
    if change == "replace-failure":
        # Receipt writes also use os.replace, so fail only the final secret replacement.
        from ai_grid_e2e import api_keys

        replace = api_keys.os.replace

        def fail_secret(source, target):
            if Path(target) == output:
                raise OSError("Cannot replace secret")
            return replace(source, target)

        monkeypatch.setattr(api_keys.os, "replace", fail_secret)
    else:
        request = api.request

        def changed_output(*args, **kwargs):
            response = request(*args, **kwargs)
            output.write_text("changed by another operation")
            return response

        monkeypatch.setattr(api, "request", changed_output)
    with pytest.raises(KeycloakError) as error:
        mint(
            api,
            inventory,
            {"name": "qe-key", "subscription": SUB},
            output,
            overwrite_secret_file=True,
        )
    assert output.read_text() == (
        "previous secret" if change == "replace-failure" else "changed by another operation"
    )
    pending = list(output.parent.glob("*.pending"))
    assert len(pending) == 1
    assert pending[0].read_text() == KEY_SECRET + "\n"
    assert pending[0].stat().st_mode & 0o777 == 0o600
    assert str(pending[0]) in str(error.value) and KEY_SECRET not in str(error.value)
    assert state["keys"] and inventory.owned(KEY)


@pytest.mark.parametrize("target", ["symlink", "directory", "public-file"])
def test_overwrite_rejects_unsafe_targets_before_mint(tmp_path, tenant, target):
    api, state = tenant
    output = tmp_path / "private/key"
    output.parent.mkdir(mode=0o700)
    if target == "symlink":
        original = tmp_path / "original"
        original.write_text("untouched")
        output.symlink_to(original)
    elif target == "directory":
        output.mkdir(mode=0o700)
    else:
        output.write_text("untouched")
        output.chmod(0o644)
    with pytest.raises(KeycloakError, match="private regular file"):
        mint(
            api,
            key_receipts(api, tmp_path / "state"),
            {"name": "qe-key"},
            output,
            overwrite_secret_file=True,
        )
    assert not any(c[:2] == ("POST", "/api-keys") for c in state["calls"])
    if target == "symlink":
        assert original.read_text() == "untouched"


def test_secret_and_inventory_survive_failed_readback(tmp_path, tenant, monkeypatch):
    api, state = tenant
    inventory = key_receipts(api, tmp_path / "state")
    monkeypatch.setattr(api, "key", Mock(side_effect=KeycloakError("Readback unavailable")))
    output = tmp_path / "private/key"
    with pytest.raises(KeycloakError, match="Readback unavailable"):
        mint(api, inventory, {"name": "qe-key", "subscription": SUB}, output)
    assert output.read_text().strip() == KEY_SECRET
    assert inventory.owned(KEY)
    assert KEY_SECRET not in inventory.path.read_text()
    assert state["keys"]


def test_error_response_never_discloses_credentials():
    def handle(request):
        return httpx.Response(401, text=KEY_SECRET)

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(KeycloakError) as error:
            TenantAPI(http, ORIGIN).authenticate()
    assert KEY_SECRET not in str(error.value)


def test_no_cluster_auth_fallback(monkeypatch):
    cluster = Mock(side_effect=AssertionError("must never read kube credentials"))
    monkeypatch.setattr(tenant_auth, "oc", cluster)
    monkeypatch.setenv("AI_GRID_TOKEN", "cluster-admin-token")
    with pytest.raises(KeycloakError, match="not signed in"):
        with user_connection({"url": ORIGIN}, interactive=False):
            pass
    cluster.assert_not_called()


@pytest.mark.parametrize("token", ["", "sha256~openshift", "sk-oai-inference-key"])
def test_not_sso_credentials_rejected(monkeypatch, token):
    monkeypatch.setenv("USER_TOKEN", token)
    with pytest.raises(KeycloakError, match="end-user SSO"):
        with user_connection({"url": ORIGIN, "user_token_env": "USER_TOKEN"}, interactive=False):
            pass


@pytest.mark.parametrize("insecure", [False, True])
def test_bearer_http_tls_and_redirects(monkeypatch, insecure):
    monkeypatch.setenv("USER_TOKEN", "real-user-sso-token")
    http = Mock()
    http.request.return_value = httpx.Response(200, json={"sub": "alice-id"})
    http.__enter__ = Mock(return_value=http)
    http.__exit__ = Mock(return_value=False)
    factory = Mock(return_value=http)
    monkeypatch.setattr(connections.httpx, "Client", factory)
    with user_connection(
        {"url": ORIGIN, "user_token_env": "USER_TOKEN", "insecure": insecure}, interactive=False
    ) as api:
        assert api.identity["sub"] == "alice-id"
    assert factory.call_args.kwargs["follow_redirects"] is False
    if insecure:
        assert factory.call_args.kwargs["verify"] is False
    else:
        assert factory.call_args.kwargs["verify"].verify_mode != 0
    assert factory.call_args.kwargs["headers"] == {"Authorization": "Bearer real-user-sso-token"}


def test_portal_envelope_and_user_identity():
    http = Mock()
    http.fetch.return_value = SimpleNamespace(status=200, json=lambda: {"data": {"sub": "alice"}})
    api = TenantAPI(http, ORIGIN, portal=True)
    assert api.authenticate()["sub"] == "alice"
    api.request("POST", "/api-keys", {"subscription": SUB})
    call = http.fetch.call_args
    assert call.args[0] == ORIGIN + "/maas-portal/maas/api/v1/api-keys"
    assert call.kwargs["data"] == {"data": {"subscription": SUB}}
    assert call.kwargs["max_redirects"] == 0


def test_sso_identity_required():
    http = Mock()
    http.request.return_value = httpx.Response(200, json={"username": "cluster-admin"})
    with pytest.raises(KeycloakError, match="SSO identity"):
        TenantAPI(http, ORIGIN).authenticate()


def test_audit_contains_no_key_secret(monkeypatch, tmp_path, tenant):
    monkeypatch.setenv("AG_AUDIT_DIR", str(tmp_path / "logs"))
    audit = Audit()
    context = active.set(audit)
    try:
        assert (
            invoke(
                monkeypatch,
                tmp_path,
                tenant,
                "create",
                "api-key",
                "qe-key",
                "--subscription",
                SUB,
                "--apply",
            )
            == 0
        )
    finally:
        active.reset(context)
        audit.close()
    logs = audit.path.read_text()
    assert KEY_SECRET not in logs
    assert "Bearer user-sso-token" not in logs
    assert "replay_command" in logs
    assert "--subscription" in logs


def test_config_and_discovery_use_public_routes_only(monkeypatch, tmp_path, listed_contexts):
    args = parser().parse_args(["create", "api-key", "qe-key", "--discovery-context", "ingress"])
    args.environment = tmp_path / "missing"
    args.environment.write_text(
        "apiVersion: ai-grid.io/v1alpha1\nkind: Config\ncurrent-context: test\n"
        "contexts: [{name: test, context: {clusters: [hub, ingress]}}]\n"
    )
    oc = Mock(
        return_value=json.dumps(
            {
                "items": [
                    {
                        "spec": {
                            "hostnames": ["tenant.example.test"],
                            "rules": [{"matches": [{"path": {"value": "/maas-api"}}]}],
                        }
                    }
                ]
            }
        )
    )
    monkeypatch.setattr(tenant_auth, "oc", oc)
    assert settings(args)["url"] == ORIGIN
    assert oc.call_args.args == (
        ["get", "httproutes", "-A", "-o", "json"],
        ClusterAccess("ingress", "ingress"),
    )


def test_tenant_config_reads_env_references_only(tmp_path):
    path = tmp_path / "environment.yaml"
    path.write_text("""apiVersion: ai-grid.io/v1alpha1
kind: Config
current-context: local
contexts:
- name: local
  context:
    clusters: [ingress]
    tenant:
      url: https://tenant.example.test
      user-token-env: USER_TOKEN
      certificate-authority: ca.pem
""")
    tenant = Environment.load(path).tenant
    assert tenant["user_token_env"] == "USER_TOKEN"
    assert tenant["ca_file"] == str(tmp_path / "ca.pem")
    path.write_text(path.read_text().replace("user-token-env: USER_TOKEN", "token: secret"))
    with pytest.raises(KeycloakError, match="Unsupported tenant"):
        Environment.load(path)


def test_audit_flags_keep_replay_and_hide_literal_token():
    args = safe_argv(
        [
            "create",
            "api-key",
            "qe-key",
            "--user-token-env",
            "USER_TOKEN",
            "--tenant-url",
            ORIGIN,
            "--token",
            KEY_SECRET,
        ]
    )
    assert "USER_TOKEN" in args
    assert KEY_SECRET not in args


def test_json_apply_has_one_result(monkeypatch, tmp_path, tenant, capsys):
    assert (
        invoke(
            monkeypatch,
            tmp_path,
            tenant,
            "create",
            "api-key",
            "qe-key",
            "--subscription",
            SUB,
            "--apply",
            "--output",
            "json",
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "created"
    assert "key" not in result


@pytest.mark.parametrize("insecure", [False, True])
def test_browser_uses_fresh_normal_portal_session(monkeypatch, insecure):
    from unittest.mock import MagicMock

    runtime = MagicMock()
    browser = runtime.chromium.launch.return_value
    context = browser.new_context.return_value
    context.request.fetch.return_value = SimpleNamespace(
        status=200, json=lambda: {"data": {"sub": "company-user-subject"}}
    )
    manager = MagicMock()
    manager.__enter__.return_value = runtime
    plugin = SimpleNamespace(sync_playwright=lambda: manager)
    monkeypatch.setattr("ai_grid_e2e.browser_login.load_playwright", lambda: plugin)
    monkeypatch.setattr(builtins, "input", Mock(side_effect=AssertionError("No Enter prompt")))
    with user_connection(
        {"url": ORIGIN, "insecure": insecure, "ephemeral": True}, interactive=True, sign_in=True
    ) as api:
        assert api.portal
        assert api.identity["sub"] == "company-user-subject"
    runtime.chromium.launch.assert_called_once_with(headless=False)
    browser.new_context.assert_called_once_with(
        **({"ignore_https_errors": True} if insecure else {})
    )
    context.new_page.return_value.goto.assert_called_once_with(
        ORIGIN + "/maas-portal/?devFeatureFlags=grid=true",
        timeout=300000,
        wait_until="domcontentloaded",
    )
    context.close.assert_called_once()
    browser.close.assert_called_once()


def test_browser_dependency_is_optional_with_actionable_error(monkeypatch):
    def unavailable(_):
        raise ImportError

    monkeypatch.setattr("ai_grid_e2e.browser_login.importlib.import_module", unavailable)
    with pytest.raises(KeycloakError, match="playwright install chromium"):
        with user_connection({"url": ORIGIN, "ephemeral": True}, interactive=True, sign_in=True):
            pass


@pytest.mark.parametrize(
    "url",
    [
        "http://tenant.test",
        "https://tenant.test/maas-api",
        "https://user:password@tenant.test",
        "https://tenant.test?token=x",
    ],
)
def test_invalid_tenant_origins_rejected(tmp_path, url):
    args = parser().parse_args(["create", "api-key", "qe-key", "--tenant-url", url])
    args.environment = tmp_path / "missing"
    args.environment.write_text(
        "apiVersion: ai-grid.io/v1alpha1\nkind: Config\ncurrent-context: test\n"
        "contexts: [{name: test, context: {clusters: [hub]}}]\n"
    )
    with pytest.raises(KeycloakError):
        settings(args)


def test_search_reads_all_pages_without_admin_filter():
    http = Mock()
    http.request.side_effect = [
        httpx.Response(200, json={"data": [KEY], "has_more": True}),
        httpx.Response(200, json={"data": [], "has_more": False}),
    ]
    api = TenantAPI(http, ORIGIN)
    assert api.keys() == [KEY]
    assert http.request.call_args.kwargs["json"] == {"pagination": {"limit": 100, "offset": 100}}


def test_mint_failure_is_not_retried_and_retains_reserved_file(tmp_path):
    http = Mock()
    http.request.side_effect = httpx.ReadTimeout("server may have created key " + KEY_SECRET)
    api = TenantAPI(http, ORIGIN)
    api.identity = {"sub": "alice"}
    inventory = key_receipts(api, tmp_path / "state")
    output = tmp_path / "private/key"
    with pytest.raises(KeycloakError, match="may have completed") as error:
        mint(api, inventory, {"name": "qe-key", "subscription": SUB}, output)
    assert KEY_SECRET not in str(error.value)
    assert http.request.call_count == 1
    assert output.exists()


def test_changed_owner_metadata_prevents_revocation(tmp_path, tenant):
    from ai_grid_e2e.api_keys import revoke

    api, state = tenant
    inventory = key_receipts(api, tmp_path / "state")
    inventory.record(KEY)
    state["keys"] = [{**KEY, "username": "bob"}]
    with pytest.raises(KeycloakError, match="ownership"):
        revoke(api, inventory, KEY)
    assert not any(call[0] == "DELETE" for call in state["calls"])


def test_recovery_receipt_preserves_username_after_readback(tmp_path, tenant):
    api, _ = tenant
    inventory = key_receipts(api, tmp_path / "state")
    recovery = {field: KEY[field] for field in ("id", "name", "subscription")}
    inventory.record(recovery)
    assert inventory.owned(KEY)
    assert not inventory.owned({**KEY, "subscription": "other"})
    assert not inventory.owned({"id": KEY["id"]})
    inventory.record(KEY)
    inventory.record(recovery)  # Smoke recovery must retain completed readback evidence.
    reloaded = key_receipts(api, inventory.path.parent)
    assert reloaded.owned(KEY)
    assert not reloaded.owned({**KEY, "username": "bob"})


def test_revocation_requires_positive_status_readback(tmp_path, tenant, monkeypatch):
    from ai_grid_e2e.api_keys import revoke

    api, state = tenant
    inventory = key_receipts(api, tmp_path / "state")
    inventory.record(KEY)
    state["keys"] = [KEY.copy()]
    monkeypatch.setattr(api, "key", Mock(side_effect=[KEY.copy(), None]))
    with pytest.raises(KeycloakError, match="not confirmed"):
        revoke(api, inventory, KEY)
    assert state["keys"][0]["status"] == "revoked"


@pytest.mark.parametrize(
    ("stage", "cause", "message"),
    [
        ("launch", "Executable doesn't exist at /private/path", "playwright install chromium"),
        ("launch", "Missing X server or $DISPLAY", "graphical desktop"),
        (
            "navigation",
            "net::ERR_CERT_COMMON_NAME_INVALID at https://tenant.test/?token=secret",
            "certificate does not match",
        ),
        (
            "navigation",
            "net::ERR_CERT_AUTHORITY_INVALID at https://tenant.test/?token=secret",
            "certificate authority",
        ),
    ],
)
def test_browser_setup_errors_are_actionable_and_sanitized(monkeypatch, stage, cause, message):
    from unittest.mock import MagicMock

    runtime = MagicMock()
    browser = runtime.chromium.launch.return_value
    if stage == "launch":
        runtime.chromium.launch.side_effect = RuntimeError(cause)
    else:
        browser.new_context.return_value.new_page.return_value.goto.side_effect = RuntimeError(
            cause
        )
    manager = MagicMock()
    manager.__enter__.return_value = runtime
    plugin = SimpleNamespace(sync_playwright=lambda: manager)
    monkeypatch.setattr("ai_grid_e2e.browser_login.load_playwright", lambda: plugin)
    with pytest.raises(KeycloakError, match=message) as caught:
        with user_connection({"url": ORIGIN, "ephemeral": True}, interactive=True, sign_in=True):
            pytest.fail("Login should fail before requesting user credentials")
    assert "token=secret" not in str(caught.value)
    assert "/private/path" not in str(caught.value)
    if stage == "navigation":
        browser.close.assert_called_once()


def test_insecure_is_explicit_and_audited(monkeypatch, tmp_path, tenant, capsys):
    monkeypatch.setenv("AG_AUDIT_DIR", str(tmp_path / "logs"))
    audit = Audit()
    context = active.set(audit)
    try:
        assert (
            invoke(
                monkeypatch,
                tmp_path,
                tenant,
                "create",
                "api-key",
                "qe-key",
                "--subscription",
                SUB,
                "--dry-run",
                "--insecure",
            )
            == 0
        )
    finally:
        active.reset(context)
        audit.close()
    events = [json.loads(line) for line in audit.path.read_text().splitlines()]
    execution = next(item for item in events if item["event"] == "execution")
    assert "--insecure" in execution["replay_argv"]
    assert "tls_verification: False" in capsys.readouterr().out
    assert (
        settings(parser().parse_args(["create", "api-key", "qe-key", "--tenant-url", ORIGIN]))[
            "insecure"
        ]
        is False
    )
    assert (
        settings(
            parser().parse_args(
                ["remove", "api-key", "qe-key", "--tenant-url", ORIGIN, "--insecure"]
            )
        )["insecure"]
        is True
    )


def test_insecure_session_records_tls_setting_without_warning(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("AG_AUDIT_DIR", str(tmp_path / "logs"))
    audit = Audit()
    context = active.set(audit)
    try:
        with pytest.raises(KeycloakError, match="not signed in"):
            with user_connection({"url": ORIGIN, "insecure": True}, interactive=False):
                pass
    finally:
        active.reset(context)
        audit.close()
    assert not capsys.readouterr().err
    events = [json.loads(line) for line in audit.path.read_text().splitlines()]
    assert events[0]["event"] == "tenant_tls"
    assert events[0]["verify_certificates"] is False
