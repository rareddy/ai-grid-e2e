"""Shared fixture composition for unit checks."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e.cluster_discovery import ClusterAccess
from ai_grid_e2e.keycloak.company import apply_company_realm
from ai_grid_e2e.keycloak.realm import RealmOptions
from ai_grid_e2e.keycloak.transport import Keycloak
from tests.support.fakes import BASE, CompanyServer, FakeBrokerSecret, Server

FIXTURE = json.loads((Path(__file__).parents[1] / "fixtures/security-contract.json").read_text())


@pytest.fixture(autouse=True)
def hub_secrets(monkeypatch) -> dict:
    """CLI realm commands write the CPA broker Secret to this in-memory hub."""
    store: dict = {}

    @contextmanager
    def open_hub(environment, name, **kwargs):
        yield FakeBrokerSecret(name, store, access=ClusterAccess("hub", "hub"))

    monkeypatch.setattr("ai_grid_e2e.realm_cli.open_broker_secret", open_hub)
    return store


@pytest.fixture
def environment() -> Iterator[tuple[Server, Keycloak]]:
    server = Server()
    with httpx.Client(base_url=BASE + "/", transport=httpx.MockTransport(server.handle)) as http:
        yield server, Keycloak(http, token="secret-admin-token")


@pytest.fixture
def users() -> Iterator[tuple[CompanyServer, Keycloak]]:
    """A native company realm made by ``ag create realm``, without directory groups."""
    server = CompanyServer()
    with httpx.Client(base_url=BASE + "/", transport=httpx.MockTransport(server.handle)) as http:
        kc = Keycloak(http, token="secret-admin-token")
        apply_company_realm(kc, RealmOptions("qe-example"), groups=())
        server.writes.clear()
        server.requests.clear()
        yield server, kc


@pytest.fixture
def listed_contexts():
    """Every context the environment lists verifies without a real kubeconfig."""
    from unittest.mock import patch

    from ai_grid_e2e.cluster_discovery import ClusterAccess

    with patch(
        "ai_grid_e2e.environment.verified_access",
        side_effect=lambda cluster, kubeconfig: ClusterAccess(
            cluster.name, cluster.context, kubeconfig
        ),
    ):
        yield
