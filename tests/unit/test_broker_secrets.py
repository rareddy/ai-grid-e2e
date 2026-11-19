"""CPA hub broker Secret transport: oc arguments, stdin-only secret bytes, hub selection."""

import base64
import json

import pytest

from ai_grid_e2e import broker_secrets
from ai_grid_e2e.broker_secrets import BrokerSecret, SecretOwner, ensure_secret
from ai_grid_e2e.environment import Cluster, Environment
from ai_grid_e2e.errors import ConfigError

VALUE = b"private-broker-credential-123"


def test_secret_bytes_travel_only_on_stdin(monkeypatch):
    calls = []
    stored: dict = {}

    def oc(arguments, context=None, kubeconfig=None, *, stdin=None):
        calls.append((arguments, context, stdin))
        if arguments[0] == "create":
            stored["secret"] = {**json.loads(stdin), "metadata": json.loads(stdin)["metadata"]}
            return ""
        if arguments[0] == "get":
            return json.dumps(stored["secret"]) if "secret" in stored else ""
        return ""

    monkeypatch.setattr(broker_secrets, "oc", oc)
    target = BrokerSecret("acme-broker", "ai-grid-idp-secrets", "hub", None)
    assert ensure_secret(target, SecretOwner("https://kc.test", "acme", "realm-id"), VALUE)
    create = next(call for call in calls if call[0][0] == "create")
    assert create[0] == ["create", "-f", "-", "--request-timeout=30s"]
    assert create[1] == "hub"
    document = json.loads(create[2])
    assert document["metadata"]["namespace"] == "ai-grid-idp-secrets"
    assert base64.b64decode(document["data"]["client-secret"]) == VALUE
    for arguments, _, _ in calls:
        assert VALUE.decode() not in " ".join(arguments)
    # Repeating with the same value verifies the owned Secret and writes nothing.
    calls.clear()
    assert not ensure_secret(target, SecretOwner("https://kc.test", "acme", "realm-id"), VALUE)
    assert all(arguments[0] == "get" for arguments, _, _ in calls)


def environment(provider: dict) -> Environment:
    return Environment(
        clusters=[Cluster("hub", "hub", "hub-context")],
        provider=provider,
    )


def test_hub_and_namespace_come_from_provider_configuration(monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def connect(cluster, network=None):
        yield type("Connection", (), {"context": cluster.context, "kubeconfig": None})()

    monkeypatch.setattr(broker_secrets, "connect_cluster", connect)
    with broker_secrets.open_broker_secret(
        environment({"context": "hub-context", "idp_secret_namespace": "idp-secrets"}),
        "acme-broker",
    ) as target:
        assert (target.context, target.namespace, target.name) == (
            "hub-context",
            "idp-secrets",
            "acme-broker",
        )
    with broker_secrets.open_broker_secret(environment({}), "acme-broker") as target:
        assert (target.context, target.namespace) == ("hub-context", "ai-grid-idp-secrets")
    with pytest.raises(ConfigError, match="needs the hub cluster"):
        with broker_secrets.open_broker_secret(None, "acme-broker"):
            pass
