"""Shared fixture composition for unit checks, including historical setup data."""

import copy
import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e.keycloak.realm import RealmOptions
from ai_grid_e2e.keycloak.transport import Keycloak
from tests.support.fakes import BASE, SHARED, FakeBrokerSecret, Server, UserServer
from tests.support.legacy_realm import apply_legacy_realm as apply_realm

FIXTURE = json.loads((Path(__file__).parents[1] / "fixtures/security-contract.json").read_text())


@pytest.fixture(autouse=True)
def hub_secrets(monkeypatch) -> dict:
    """CLI realm commands write the CPA broker Secret to this in-memory hub."""
    store: dict = {}

    @contextmanager
    def open_hub(environment, name, **kwargs):
        yield FakeBrokerSecret(name, store, context="hub")

    monkeypatch.setattr("ai_grid_e2e.realm_cli.open_broker_secret", open_hub)
    return store


@pytest.fixture
def environment() -> Iterator[tuple[Server, Keycloak]]:
    server = Server()
    with httpx.Client(base_url=BASE + "/", transport=httpx.MockTransport(server.handle)) as http:
        yield server, Keycloak(http, token="secret-admin-token")


@pytest.fixture
def users() -> Iterator[tuple[UserServer, Keycloak]]:
    server = UserServer()
    with httpx.Client(base_url=BASE + "/", transport=httpx.MockTransport(server.handle)) as http:
        kc = Keycloak(http, token="secret-admin-token")
        apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
        server.writes.clear()
        server.requests.clear()
        yield server, kc


@pytest.fixture
def flat():
    server = UserServer()
    server.data[SHARED + "/clients/portal/protocol-mappers/models"] = copy.deepcopy(
        FIXTURE["shared_mappers"]
    )
    server.data[SHARED + "/identity-provider/instances/existing/mappers"] = []
    server.data[SHARED + "/users/profile"] = {"unmanagedAttributePolicy": "ADMIN_EDIT"}
    with httpx.Client(base_url=BASE + "/", transport=httpx.MockTransport(server.handle)) as http:
        yield server, Keycloak(http, token="secret-admin-token")
