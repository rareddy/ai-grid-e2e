"""CPA hub broker Secret transport: oc arguments, stdin-only secret bytes, hub selection."""

import base64
import json

import pytest

from ai_grid_e2e import broker_secrets
from ai_grid_e2e.broker_secrets import BrokerSecret, SecretOwner, ensure_secret
from ai_grid_e2e.cluster_discovery import ClusterAccess
from ai_grid_e2e.environment import Cluster, Environment
from ai_grid_e2e.errors import AgError, ConfigError

VALUE = b"private-broker-credential-123"


def test_secret_bytes_travel_only_on_stdin(monkeypatch):
    calls = []
    stored: dict = {}

    def oc(arguments, access, *, stdin=None):
        calls.append((arguments, access.context, stdin))
        if arguments[0] == "create":
            stored["secret"] = {**json.loads(stdin), "metadata": json.loads(stdin)["metadata"]}
            return ""
        if arguments[0] == "get":
            return json.dumps(stored["secret"]) if "secret" in stored else ""
        return ""

    monkeypatch.setattr(broker_secrets, "oc", oc)
    target = BrokerSecret("acme-broker", "ai-grid-idp-secrets", ClusterAccess("hub", "hub"))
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


def test_hub_and_namespace_come_from_provider_configuration(listed_contexts):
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


def test_removal_deletes_only_the_reviewed_secret_version(monkeypatch):
    owner = SecretOwner("https://kc.test", "acme", "realm-id")
    stored = {
        "kind": "Secret",
        "metadata": {
            "name": "acme-broker",
            "uid": "uid-1",
            "resourceVersion": "7",
            "labels": dict([broker_secrets.MANAGED_BY]),
            "annotations": owner.annotations(),
        },
    }
    calls = []

    def oc(arguments, access, *, stdin=None):
        calls.append((arguments, stdin))
        if arguments[0] == "get":
            return json.dumps(stored) if stored else ""
        stored.clear()
        return ""

    monkeypatch.setattr(broker_secrets, "oc", oc)
    target = BrokerSecret("acme-broker", "idp", ClusterAccess("hub", "hub"))
    plan = broker_secrets.plan_secret_removal(target, owner)
    # Another operation edits the Secret after review: same uid, new version.
    stored["metadata"]["resourceVersion"] = "8"
    with pytest.raises(AgError, match="changed after review"):
        broker_secrets.remove_secret(plan, owner)
    assert stored and all(arguments[0] == "get" for arguments, _ in calls)
    # Unchanged: the API server is asked to enforce the reviewed uid and version.
    plan = broker_secrets.plan_secret_removal(target, owner)
    broker_secrets.remove_secret(plan, owner)
    arguments, body = next(call for call in calls if call[0][0] == "delete")
    assert arguments[:3] == ["delete", "--raw", "/api/v1/namespaces/idp/secrets/acme-broker"]
    assert json.loads(body)["preconditions"] == {"uid": "uid-1", "resourceVersion": "8"}
