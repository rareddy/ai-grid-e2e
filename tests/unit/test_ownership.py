"""Ownership module: receipt stores, resource markers and the unmanaged-removal policy."""

import json

import pytest

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.ownership import (
    Annotation,
    Attribute,
    OwnershipMarker,
    ReceiptStore,
    require_owned,
)


def store(directory, scope=("https://cpa.test", "alice"), **options):
    options.setdefault("fields", ("name", "subscription"))
    options.setdefault("match", ("id", "name"))
    return ReceiptStore(directory, scope, label="test", **options)


def test_receipts_are_scoped_and_persist_only_allowlisted_strings(tmp_path):
    alice = store(tmp_path)
    bob = store(tmp_path, scope=("https://cpa.test", "bob"))
    assert alice.path != bob.path
    alice.record({"id": "k1", "name": "qe", "subscription": "s", "key": "secret", "count": 3})
    assert json.loads(alice.path.read_text()) == {
        "k1": {"id": "k1", "name": "qe", "subscription": "s"}
    }
    assert store(tmp_path).owned({"id": "k1", "name": "qe"})
    assert not bob.owned({"id": "k1", "name": "qe"})


def test_owned_requires_every_matched_field_to_agree(tmp_path):
    receipts = store(tmp_path)
    receipts.record({"id": "k1", "name": "qe", "subscription": "s"})
    assert receipts.owned({"id": "k1", "name": "qe", "subscription": "other"})
    assert not receipts.owned({"id": "k1", "name": "renamed"})
    assert not receipts.owned({"id": "k2", "name": "qe"})
    assert not receipts.owned({"name": "qe"})


def test_discard_and_locked_reload_share_one_file(tmp_path):
    first, second = store(tmp_path), store(tmp_path)
    first.record({"id": "k1", "name": "qe"})
    with second.locked() as current:
        assert current.owned({"id": "k1", "name": "qe"})
        current.discard("k1")
    assert not store(tmp_path).records


@pytest.mark.parametrize(
    "content",
    [
        {"k1": {"id": "other"}},
        {"k1": {"id": "k1", "secret": "x"}},
        {"k1": {"id": "k1", "name": 3}},
        {"k1": "not-a-record"},
        {"": {"id": ""}},
    ],
)
def test_invalid_receipts_fail_closed(tmp_path, content):
    receipts = store(tmp_path)
    receipts.path.write_text(json.dumps(content))
    receipts.path.chmod(0o600)
    with pytest.raises(AgError, match="Invalid test ownership inventory"):
        store(tmp_path)


def test_record_requires_a_server_id(tmp_path):
    with pytest.raises(AgError, match="server ID"):
        store(tmp_path).record({"name": "qe"})


@pytest.mark.parametrize(
    ("location", "resource"),
    [
        (Annotation("ag-owner"), {"metadata": {"name": "x"}}),
        (Attribute("ag_owner"), {"name": "x"}),
    ],
)
def test_markers_stamp_and_recognize_only_their_own_kind(location, resource):
    marker = OwnershipMarker("model", location)
    token = marker.stamp(resource)
    assert token.startswith("ag-model:") and marker.token(resource) == token
    assert marker.owns(resource)
    assert not OwnershipMarker("subscription", location).owns(resource)
    assert not marker.owns({})


def test_attribute_markers_must_be_single_valued():
    marker = OwnershipMarker("group", Attribute("ag_owner"))
    token = marker.stamp({})
    assert not marker.owns({"attributes": {"ag_owner": [token, token]}})
    assert not marker.owns({"attributes": {"ag_owner": token}})
    assert not marker.owns({"attributes": {"ag_owner": ["ag-group:not-hex"]}})


def test_unmanaged_policy_refuses_then_warns_only_when_allowed():
    assert require_owned(True, "model", allow_unmanaged=False) == []
    with pytest.raises(AgError, match="Model has no utility ownership marker.*--allow-unmanaged"):
        require_owned(False, "model", allow_unmanaged=False)
    assert require_owned(False, "model", allow_unmanaged=True) == [
        "Unmanaged model: this utility cannot establish its creator."
    ]
    with pytest.raises(AgError, match="no utility creation receipt"):
        require_owned(False, "organization", allow_unmanaged=False, evidence="creation receipt")
