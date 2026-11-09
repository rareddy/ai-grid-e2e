"""Review regressions at public library interfaces, without live services."""

import threading

import httpx
import pytest

from ai_grid_e2e.errors import HttpStatusError
from ai_grid_e2e.inference import request_raw as inference_raw
from ai_grid_e2e.keycloak.transport import KeycloakError, ReadOnlyKeycloak
from ai_grid_e2e.policy import is_protected, protection_scope
from ai_grid_e2e.private_files import locked_file
from ai_grid_e2e.provider import Provider
from ai_grid_e2e.tenant import TenantAPI


def test_provider_raw_retains_denial_without_business_validation():
    def handle(request):
        assert b'"cpu":"invalid"' in request.content
        return httpx.Response(
            400,
            json={"code": "invalid_argument", "message": "private-body"},
            headers={"retry-after": "2", "set-cookie": "private-cookie"},
        )

    with httpx.Client(
        base_url="https://provider.test", transport=httpx.MockTransport(handle)
    ) as http:
        provider = Provider(http, "private-token")
        response = provider.request_raw("Models", "Create", {"cpu": "invalid"})
        assert response.status_code == 400 and response.product_code == "invalid_argument"
        assert response.headers == {"retry-after": "2", "content-type": "application/json"}
        assert "private-body" not in repr(response)
        with pytest.raises(HttpStatusError) as failure:
            provider.call("Models", "Create", {"cpu": "invalid"})
        assert failure.value.status_code == 400


def test_tenant_404_is_optional_only_at_explicit_call_sites():
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(404, json={}))
    ) as http:
        tenant = TenantAPI(http, "https://tenant.test")
        assert tenant.request_raw("GET", "/models").status_code == 404
        with pytest.raises(HttpStatusError) as failure:
            tenant.request("GET", "/models")
        assert failure.value.status_code == 404
        assert tenant.key("missing") is None


def test_inference_raw_allows_negative_protocol_assertions():
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(429, json={"error": {"code": "quota"}})
        )
    ) as http:
        with inference_raw(
            http, "https://grid.test/v1/chat/completions", "private-key", {}
        ) as response:
            assert response.status_code == 429
            assert response.json()["error"]["code"] == "quota"


def test_readonly_directory_transport_rejects_writes_before_network():
    calls = []
    with httpx.Client(
        base_url="https://keycloak.test",
        transport=httpx.MockTransport(
            lambda request: calls.append(request) or httpx.Response(200, json=[])
        ),
    ) as http:
        client = ReadOnlyKeycloak(http, token="private-token")
        with pytest.raises(KeycloakError):
            client.api("/admin/realms/saas", "DELETE")
        assert calls == []
        assert client.api("/admin/realms") == []


def test_protection_is_case_insensitive_extensible_and_seeded():
    for kind, name in (
        ("realm", "MAIN"),
        ("realm", "grid-tenant-3-idp"),
        ("organization", "Grid Tenant 17"),
        ("cluster", "HUB"),
    ):
        assert is_protected(kind, name)
    with protection_scope({"organizations": ("customer-production",)}):
        assert is_protected("organization", "Customer-Production")
    assert not is_protected("organization", "customer-production")


def test_concurrent_first_operation_locks_do_not_race(tmp_path):
    lock = tmp_path / "private" / "operation.lock"
    outcomes, errors = [], []
    barrier = threading.Barrier(2)

    def acquire():
        try:
            barrier.wait(timeout=5)
            with locked_file(lock):
                outcomes.append("acquired")
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=acquire) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    assert not errors and outcomes == ["acquired", "acquired"]
    assert lock.stat().st_mode & 0o777 == 0o600


def test_cluster_guard_ignores_models_placed_on_other_clusters():
    from unittest.mock import Mock

    from ai_grid_e2e.resource_cli import cluster_guard

    provider = Mock()
    provider.items.return_value = [
        {
            "id": "other-model",
            "spec": {"placement": {"labelSelector": {"matchLabels": {"location": "elsewhere"}}}},
        }
    ]
    current = {
        "id": "qe-inf",
        "metadata": {
            "labels": {"location": "here", "ai-grid/enabled": "true", "ai-grid/role": "inference"}
        },
    }
    updated = {"metadata": {"labels": {"location": "here", "ai-grid/role": "inference"}}}
    assert cluster_guard(provider, current, updated)
    provider.items.assert_called_once_with("Models")


def test_cluster_guard_blocks_only_withdrawn_model_selector():
    from unittest.mock import Mock

    from ai_grid_e2e.resource_cli import cluster_guard

    provider = Mock()
    provider.items.return_value = [
        {
            "id": "placed",
            "spec": {"placement": {"labelSelector": {"matchLabels": {"location": "here"}}}},
        }
    ]
    current = {"id": "qe-inf", "metadata": {"labels": {"location": "here"}}}
    with pytest.raises(KeycloakError):
        cluster_guard(provider, current, {"metadata": {"labels": {"location": "elsewhere"}}})
    assert not cluster_guard(
        provider, current, {"metadata": {"labels": {"location": "here", "unrelated": "value"}}}
    )


def test_lock_does_not_relabel_operation_io_errors(tmp_path):
    with pytest.raises(OSError, match="operation"):
        with locked_file(tmp_path / "private" / "lock"):
            raise OSError("operation")
