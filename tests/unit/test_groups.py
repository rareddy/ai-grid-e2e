"""Offline group lifecycle and user assignment contracts; no live acceptance claims."""

import json
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e.cli import main
from ai_grid_e2e.keycloak.groups import GroupOptions, apply_group, plan_group, remove_group
from ai_grid_e2e.keycloak.ownership import OWNER
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.keycloak.users import UserOptions, apply_user, discover_user_groups
from tests.support.fakes import BASE, COMPANY, SHARED


def test_group_preview_and_repeated_create_preserve_existing_definition(users) -> None:
    server, kc = users
    options = GroupOptions("qe-example", "research")
    assert plan_group(kc, options).actions
    assert not server.writes
    created = apply_group(kc, options)
    group = server.data[COMPANY + "/groups/" + created["group_id"]]
    assert group["attributes"][OWNER][0].startswith("ag-group:")
    writes = list(server.writes)
    assert apply_group(kc, options)["actions"] == []
    assert server.writes == writes
    assert discover_user_groups(kc, UserOptions("qe-example", "qe-bob")) == ("research",)


def test_existing_unmanaged_group_is_reused_without_stamping_ownership(users) -> None:
    server, kc = users
    group = {"id": "manual", "name": "research", "attributes": {"existing": ["value"]}}
    server.data[COMPANY + "/groups"] = [group]
    server.data[COMPANY + "/groups/manual"] = group
    assert apply_group(kc, GroupOptions("qe-example", "research"))["actions"] == []
    assert not server.writes
    assert OWNER not in group["attributes"]


def test_nested_group_needs_existing_parent_and_removal_refuses_children(users) -> None:
    server, kc = users
    with pytest.raises(KeycloakError, match="Parent group"):
        apply_group(kc, GroupOptions("qe-example", "research/inference"))
    assert not server.writes
    apply_group(kc, GroupOptions("qe-example", "research"))
    apply_group(kc, GroupOptions("qe-example", "research/inference"))
    with pytest.raises(KeycloakError, match="subgroups"):
        remove_group(kc, GroupOptions("qe-example", "research"), allow_unmanaged=True)
    assert remove_group(kc, GroupOptions("qe-example", "research/inference"))["status"] == "removed"


def test_owned_group_removal_is_idempotent(users) -> None:
    _, kc = users
    options = GroupOptions("qe-example", "research")
    apply_group(kc, options)
    assert plan_group(kc, options, removing=True).actions
    assert remove_group(kc, options)["status"] == "removed"
    assert remove_group(kc, options)["completed_actions"] == []


def test_unmanaged_removal_requires_explicit_selection(users) -> None:
    server, kc = users
    options = GroupOptions("qe-example", "research")
    group_id = apply_group(kc, options)["group_id"]
    server.data[COMPANY + "/groups/" + group_id]["attributes"] = {}
    server.writes.clear()
    with pytest.raises(KeycloakError, match="ownership"):
        remove_group(kc, options)
    assert not server.writes
    assert remove_group(kc, options, allow_unmanaged=True)["status"] == "removed"


@pytest.mark.parametrize("realm", ["master", "main", "saas", "other-shared"])
def test_group_operations_protect_shared_and_administration_realms(users, realm: str) -> None:
    server, kc = users
    with pytest.raises(KeycloakError):
        apply_group(kc, GroupOptions(realm, "research", shared_realm="other-shared"))
    with pytest.raises(KeycloakError):
        remove_group(
            kc, GroupOptions(realm, "research", shared_realm="other-shared"), allow_unmanaged=True
        )
    assert not server.requests
    assert not server.writes


@pytest.mark.parametrize("name", ["", "/users", "team//users", "../users", "team,users"])
def test_invalid_group_names_fail_before_requests(users, name: str) -> None:
    server, kc = users
    with pytest.raises(KeycloakError):
        apply_group(kc, GroupOptions("qe-example", name))
    assert not server.requests
    assert not server.writes


def test_user_joins_defined_group_and_receives_maas_claims(users) -> None:
    server, kc = users
    group_options = GroupOptions("qe-example", "research")
    group_id = apply_group(kc, group_options)["group_id"]
    options = UserOptions(
        "qe-example",
        "qe-bob",
        email="bob@company.test",
        groups=("research",),
        verify_test_email=True,
    )
    result = apply_user(kc, options, password="initial-secret")
    user_path = COMPANY + "/users/" + result["user_id"]
    assert server.data[user_path]["emailVerified"] is True
    assert [group["id"] for group in server.data[user_path + "/groups"]] == [group_id]
    assert result["maas_groups"] == ["actual-generated-org-id/research"]
    writes = list(server.writes)
    apply_user(kc, options)
    assert server.writes == writes
    with pytest.raises(KeycloakError, match="members"):
        remove_group(kc, group_options, allow_unmanaged=True)
    assert not any(path.startswith(SHARED) for _, path, _ in server.writes)


def test_user_email_is_verified_by_default_and_repairs_existing_state(users) -> None:
    server, kc = users
    options = UserOptions("qe-example", "qe-bob", email="bob@company.example")
    result = apply_user(kc, options, password="initial-secret")
    user_path = COMPANY + "/users/" + result["user_id"]
    assert server.data[user_path]["emailVerified"] is True
    assert server.data[user_path]["requiredActions"] == []
    server.data[user_path]["emailVerified"] = False
    server.data[user_path]["requiredActions"] = ["VERIFY_EMAIL", "UPDATE_PASSWORD"]
    server.writes.clear()
    # Existing email is enough; callers need not supply it again or reset credentials.
    apply_user(kc, UserOptions("qe-example", "qe-bob"))
    assert server.data[user_path]["emailVerified"] is True
    assert server.data[user_path]["requiredActions"] == ["UPDATE_PASSWORD"]
    assert server.writes == [
        (
            "PUT",
            user_path,
            {
                "emailVerified": True,
                "requiredActions": ["UPDATE_PASSWORD"],
            },
        )
    ]
    writes = list(server.writes)
    apply_user(kc, options)
    assert server.writes == writes


def test_email_verification_clears_only_verify_email_action(users) -> None:
    server, kc = users
    options = UserOptions("qe-example", "qe-bob", email="bob@company.test", verify_test_email=True)
    result = apply_user(kc, options, password="initial-secret")
    user_path = COMPANY + "/users/" + result["user_id"]
    server.data[user_path]["requiredActions"] = ["VERIFY_EMAIL", "UPDATE_PASSWORD"]
    server.writes.clear()
    apply_user(kc, options)
    assert server.data[user_path]["emailVerified"] is True
    assert server.data[user_path]["requiredActions"] == ["UPDATE_PASSWORD"]
    assert server.writes == [("PUT", user_path, {"requiredActions": ["UPDATE_PASSWORD"]})]


def test_nested_group_name_is_preserved_in_audit_replay() -> None:
    from ai_grid_e2e.audit import replay

    args = ["create", "group", "engineering/inference", "--realm", "qe-company", "--apply"]
    assert replay(args)["replay_argv"] == ["ag", *args]


def test_cli_group_preview_apply_removal_confirmation_and_audit(
    users, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server, _ = users
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "secret-admin-token")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    client_class = httpx.Client

    def client(**kwargs):
        return client_class(**kwargs, transport=httpx.MockTransport(server.handle))

    monkeypatch.setattr("ai_grid_e2e.connections.httpx.Client", client)
    create = ["create", "group", "research", "--realm", "qe-example", "--url", BASE, "-o", "json"]
    assert main(create) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "preview"
    assert not server.writes
    assert main([*create, "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "configured"
    remove = ["remove", *create[1:], "--apply"]
    writes = list(server.writes)
    assert main(remove) == 1
    assert "confirmation" in capsys.readouterr().err
    assert server.writes == writes
    assert main([*remove, "--confirm-group", "wrong/research"]) == 1
    capsys.readouterr()
    assert server.writes == writes
    assert main([*remove, "--confirm-group", "qe-example/research"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "removed"
    logs = [
        json.loads(line)
        for file in (tmp_path / ".logs").glob("*.log")
        for line in file.read_text().splitlines()
    ]
    execution = [entry for entry in logs if entry["event"] == "execution"][-1]
    assert "--confirm-group" not in execution["replay_argv"]
    assert "--realm" in execution["replay_argv"]
    assert "secret-admin-token" not in json.dumps(logs)
