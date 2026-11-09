"""Regression coverage for self-review and Opus section 14 findings."""

from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from ai_grid_e2e import audit, resource_cli
from ai_grid_e2e.api_keys import KeyInventory, mint
from ai_grid_e2e.cli import parser
from ai_grid_e2e.cli_support import confirm_removal
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.models import ModelOptions
from ai_grid_e2e.policy import protection_scope
from ai_grid_e2e.tenant import TenantAPI


@pytest.mark.parametrize(
    "change", [{"ai-grid/enabled": "false"}, {"ai-grid/enabled": None}, {"ai-grid/role": "ingress"}]
)
def test_capacity_withdrawal_refuses_model_whose_name_selector_still_matches(change):
    provider = Mock()
    provider.items.return_value = [
        ModelOptions("qe-model", "hf://org/model", ("qe-inf",)).desired()
    ]
    current = {
        "id": "qe-inf",
        "metadata": {
            "labels": {"name": "qe-inf", "ai-grid/enabled": "true", "ai-grid/role": "inference"}
        },
    }
    updated = deepcopy(current)
    updated["metadata"]["labels"].update(change)
    with pytest.raises(AgError, match="withdraws deployed model"):
        resource_cli.cluster_guard(provider, current, updated)
    provider.call.assert_not_called()


@pytest.mark.parametrize("name", ["saas", "grid-tenant-1", "qe-protected", "Bad Name", "a..b", ""])
def test_organization_patch_checks_resulting_name_before_update(monkeypatch, name):
    provider = Mock()
    provider.items.return_value = [
        {"id": "qe-org-id", "metadata": {"name": "qe-company", "version": 1}, "spec": {}}
    ]

    @contextmanager
    def connection(_):
        yield provider

    monkeypatch.setattr(resource_cli, "resolve_provider_target", lambda _: None)
    monkeypatch.setattr(resource_cli, "provider_connection", connection)
    import json

    args = parser().parse_args(
        [
            "patch",
            "organization",
            "qe-company",
            "-p",
            json.dumps({"metadata": {"name": name}}),
            "--apply",
        ]
    )
    with protection_scope({"organizations": ("qe-protected",)}):
        with pytest.raises(AgError):
            resource_cli.provider_resource_command(args)
    provider.call.assert_not_called()


def test_noninteractive_removal_never_prompts_even_with_terminal(monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    ask = Mock(side_effect=AssertionError("No prompt without -i"))
    monkeypatch.setattr("builtins.input", ask)
    args = SimpleNamespace(kind="realm", confirm_realm=None, interactive=False)
    with pytest.raises(AgError, match="requires confirmation"):
        confirm_removal(args, "qe-company")
    ask.assert_not_called()


@pytest.mark.parametrize("failure_event", ["tenant_request", "api_key_created"])
@pytest.mark.parametrize("portal", [False, True])
def test_key_secret_and_receipt_saved_before_post_response_audit_failure(
    monkeypatch, tmp_path, failure_event, portal
):
    payload = {"id": "qe-key-id", "key": "offline-one-time-key"}
    calls = []

    def backend(request):
        calls.append(request.method)
        return httpx.Response(201, json=payload)

    def record(name, **fields):
        if name == failure_event:
            raise audit.AuditError("Injected audit failure")

    monkeypatch.setattr(audit, "event", record)
    with httpx.Client(transport=httpx.MockTransport(backend)) as http:
        if portal:
            response = SimpleNamespace(
                status=201, headers={}, json=lambda: {"data": payload}, dispose=Mock()
            )

            def fetch(*args, **kwargs):
                calls.append(kwargs["method"])
                return response

            transport = SimpleNamespace(fetch=fetch)
        else:
            transport = http
        api = TenantAPI(transport, "https://tenant.test", portal=portal)
        api.identity = {"sub": "qe-user"}
        inventory = KeyInventory(api, tmp_path / "inventory")
        output = tmp_path / "secrets" / "key"
        with pytest.raises(audit.AuditError):
            mint(api, inventory, {"name": "qe-key", "subscription": "qe-sub"}, output)
        assert calls == ["POST"]
        assert output.read_text() == payload["key"] + "\n"
        restored = KeyInventory(api, inventory.path.parent)
        assert restored.owned({"id": "qe-key-id", "name": "qe-key", "subscription": "qe-sub"})


@pytest.mark.parametrize("value", [[], None, {"qe-id": []}, {"qe-id": {"id": "other"}}])
def test_key_inventory_rejects_invalid_local_records(tmp_path, value):
    import json

    api = SimpleNamespace(origin="https://tenant.test", identity={"sub": "qe-user"})
    inventory = KeyInventory(api, tmp_path)
    inventory.path.write_text(json.dumps(value))
    inventory.path.chmod(0o600)
    with pytest.raises(AgError):
        KeyInventory(api, tmp_path)


def test_key_inventory_rejects_symlink(tmp_path):
    api = SimpleNamespace(origin="https://tenant.test", identity={"sub": "qe-user"})
    inventory = KeyInventory(api, tmp_path)
    target = tmp_path / "outside.json"
    target.write_text("{}")
    target.chmod(0o600)
    inventory.path.symlink_to(target)
    with pytest.raises(AgError):
        KeyInventory(api, tmp_path)


def test_cleanup_retains_first_sanitized_http_failure(monkeypatch, tmp_path):
    import json

    from ai_grid_e2e.errors import HttpStatusError
    from ai_grid_e2e.testing.resources import OwnedTestKey

    monkeypatch.chdir(tmp_path)
    api = Mock(origin="https://tenant.test", identity={"sub": "qe-user"})
    api.keys.return_value = []
    owned = OwnedTestKey(api, "qe-run", "qe-sub")
    owned.begin()
    owned.record_created("qe-id")
    api.key.side_effect = HttpStatusError(
        "secret-bearing message", service="tenant", status_code=503, product_code="unavailable"
    )
    for _ in range(2):
        with pytest.raises(AgError, match="cleanup is unconfirmed"):
            owned.cleanup()
    receipt = (owned.directory / "run.json").read_text()
    assert "secret-bearing" not in receipt
    assert json.loads(receipt)["cleanup_error"] == {
        "exception_type": "HttpStatusError",
        "status_code": 503,
        "product_code": "unavailable",
    }


def test_explicit_proxy_and_bypass_are_shared_with_browser_and_not_persisted(monkeypatch):
    from ai_grid_e2e.browser_sessions import SessionSpec
    from ai_grid_e2e.connections import http_client, tls_context
    from ai_grid_e2e.network import NetworkPolicy

    monkeypatch.setenv("QE_PROXY", "http://qe-user:offline-password@proxy.test:8080")
    network = {"proxy-env": "QE_PROXY", "no-proxy": ["localhost", ".internal.test"]}
    policy = NetworkPolicy.resolve(network)
    browser = policy.browser_proxy()
    assert browser == {
        "server": "http://proxy.test:8080",
        "username": "qe-user",
        "password": "offline-password",
        "bypass": "localhost,.internal.test",
    }
    with http_client(verify=tls_context(), network=network) as http:
        assert http._transport_for_url(httpx.URL("https://localhost")) is http._transport
        assert http._transport_for_url(httpx.URL("https://app.internal.test")) is http._transport
        assert http._transport_for_url(httpx.URL("https://external.test")) is not http._transport
    spec = SessionSpec.from_config({"url": "https://tenant.test", "network": network})
    assert "offline-password" not in str(spec.initial())
    monkeypatch.setenv("QE_PROXY", "http://qe-user:changed-password@proxy.test:8080")
    assert (
        SessionSpec.from_config({"url": "https://tenant.test", "network": network}).network_id
        != spec.network_id
    )


@pytest.mark.parametrize(
    "network",
    [
        {"proxy": "http://user:secret@proxy.test"},
        {"proxy-env": "UNSET_QE_PROXY"},
        {"proxy": "file:///tmp/socket"},
        {"no-proxy": ["https://host/path"]},
        [],
    ],
)
def test_invalid_network_settings_fail_without_echoing_credentials(monkeypatch, network):
    from ai_grid_e2e.network import NetworkPolicy

    monkeypatch.delenv("UNSET_QE_PROXY", raising=False)
    with pytest.raises(AgError) as error:
        NetworkPolicy.resolve(network)
    assert "user:secret" not in str(error.value)


def test_audit_policy_tracks_parser_options_and_omits_inline_bodies():
    import argparse

    from ai_grid_e2e.audit import safe_argv
    from ai_grid_e2e.cli_audit import audit_option_policies

    policies = audit_option_policies()

    def visit(command):
        for action in command._actions:
            for flag in action.option_strings:
                assert policies[flag] in {"value", "flag", "omit"}
            if isinstance(action, argparse._SubParsersAction):
                for child in action.choices.values():
                    visit(child)

    visit(parser())
    assert policies["--patch"] == policies["-p"] == "omit"
    assert policies["--filename"] == "value"
    assert "secret-patch-body" not in str(
        safe_argv(
            [
                "patch",
                "model",
                "qe-model",
                "--patch",
                "secret-patch-body",
            ]
        )
    )


def test_browser_rejects_changed_network_before_reusing_cookies(tmp_path):
    from ai_grid_e2e.browser_sessions import BrowserOwner
    from ai_grid_e2e.private_files import write_private

    path = tmp_path / "private" / "session.json"
    write_private(path, {"network_id": "old-network"})
    owner = BrowserOwner(path)
    with pytest.raises(AgError, match="network settings differ"):
        owner.acquire({"network_id": "new-network"})


def test_explicit_bypass_all_disables_proxy_for_httpx_and_chromium():
    from ai_grid_e2e.connections import http_client, tls_context
    from ai_grid_e2e.network import NetworkPolicy

    config = {"proxy": "http://proxy.test:8080", "no-proxy": ["*"]}
    policy = NetworkPolicy.resolve(config)
    assert policy.browser_proxy() == {"server": "direct://"}
    assert policy.binding() != "direct"
    with http_client(verify=tls_context(), network=config) as http:
        assert http._transport_for_url(httpx.URL("https://outside.test")) is http._transport


def test_private_inventory_reader_rejects_fifo_without_waiting(tmp_path):
    import os

    from ai_grid_e2e.private_files import read_private

    path = tmp_path / "metadata"
    os.mkfifo(path, 0o600)
    with pytest.raises(AgError, match="Private metadata"):
        read_private(path)


def test_audit_failure_before_key_request_prevents_creation(monkeypatch, tmp_path):
    calls = []

    def fail(name, **fields):
        if name == "tenant_request_start":
            raise audit.AuditError("Unavailable audit")

    monkeypatch.setattr("ai_grid_e2e.tenant.event", fail)
    with httpx.Client(transport=httpx.MockTransport(lambda request: calls.append(request))) as http:
        api = TenantAPI(http, "https://tenant.test")
        api.identity = {"sub": "qe-user"}
        inventory = KeyInventory(api, tmp_path / "inventory")
        with pytest.raises(audit.AuditError):
            mint(api, inventory, {"name": "qe-key", "subscription": "qe-sub"}, tmp_path / "key")
    assert not calls and not inventory.path.exists()
