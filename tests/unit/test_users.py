"""Offline user provisioning contracts; not execution of CPA-GIT-13/RHAI-19925."""

import json
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e.cli import main
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.groups import GroupOptions, apply_group
from ai_grid_e2e.keycloak.transport import Keycloak, KeycloakError
from ai_grid_e2e.keycloak.users import (
    USER_MARKER,
    UserOptions,
    apply_user,
    discover_user_groups,
    plan_user,
    plan_user_removal,
    remove_user,
)
from tests.support.fakes import BASE, COMPANY, SHARED, UserServer


def define(kc: Keycloak, *names: str) -> None:
    for name in names:
        apply_group(kc, GroupOptions("qe-example", name))


def test_preview_needs_no_password_or_writes(users: tuple[UserServer, Keycloak]) -> None:
    server, kc = users
    define(kc, "users")
    server.writes.clear()
    result = plan_user(kc, UserOptions("qe-example", "qe-bob", groups=("users",))).summary()
    assert "organization_id" not in result
    assert result["maas_groups"] == ["users"]
    assert result["maas_roles"] == ["users"]
    assert not server.writes


def test_admin_groups_preserve_broker_and_do_not_touch_shared_realm(
    users: tuple[UserServer, Keycloak],
) -> None:
    server, kc = users
    define(kc, "users", "admins")
    result = apply_user(
        kc,
        UserOptions(
            "qe-example",
            "qe-bob",
            email="Bob@Company.test",
            groups=("users", "admins"),
            verify_test_email=True,
        ),
        password="new-user-secret",
    )
    assert result["maas_groups"] == ["admins", "users"]
    # Both roles come from the groups; nothing is mapped onto the user directly.
    assert result["maas_roles"] == ["admins", "users"]
    assert not any("/users/" in path and "/role-mappings/" in path for _, path, _ in server.writes)
    created = next(
        body for method, path, body in server.writes if method == "POST" and path.endswith("/users")
    )
    assert created["credentials"] == [
        {"type": "password", "value": "new-user-secret", "temporary": False}
    ]
    assert "new-user-secret" not in json.dumps(result)
    assert not any(path.startswith(SHARED) for _, path, _ in server.writes)


def test_repeat_and_add_groups_never_reset_password(users: tuple[UserServer, Keycloak]) -> None:
    server, kc = users
    define(kc, "ai-grid-users", "ai-grid-admins")
    basic = UserOptions("qe-example", "qe-bob", groups=("ai-grid-users",))
    apply_user(kc, basic, password="initial-secret")
    writes = len(server.writes)
    apply_user(kc, basic, password="must-not-be-used")
    assert len(server.writes) == writes
    apply_user(kc, UserOptions("qe-example", "qe-bob", groups=("ai-grid-admins",)))
    later = server.writes[writes:]
    assert [(method, "/groups/" in path) for method, path, _ in later] == [("PUT", True)]
    assert len([w for w in server.writes if w[:2] == ("POST", COMPANY + "/users")]) == 1


def test_missing_password_fails_before_writes(users: tuple[UserServer, Keycloak]) -> None:
    server, kc = users
    with pytest.raises(KeycloakError, match="requires a password"):
        apply_user(kc, UserOptions("qe-example", "qe-bob"))
    assert not server.writes


def test_temporary_password_request_is_rejected_before_network(
    users: tuple[UserServer, Keycloak],
) -> None:
    server, kc = users
    with pytest.raises(KeycloakError, match="passwords must be permanent"):
        apply_user(
            kc, UserOptions("qe-example", "qe-bob", permanent_password=False), password="secret"
        )
    assert not server.writes


def test_missing_ownership_readback_is_reported_as_partial(
    users: tuple[UserServer, Keycloak],
) -> None:
    server, kc = users
    server.drop_owner = True
    with pytest.raises(KeycloakError, match="ownership marker was not retained"):
        apply_user(kc, UserOptions("qe-example", "qe-bob"), password="initial-secret")
    assert server.data[COMPANY + "/users"]
    # It is not safe to silently claim ownership on retry or deletion.
    with pytest.raises(KeycloakError, match="no utility ownership"):
        remove_user(kc, UserOptions("qe-example", "qe-bob"))


def test_email_collision_and_identity_change_are_rejected(
    users: tuple[UserServer, Keycloak],
) -> None:
    server, kc = users
    options = UserOptions("qe-example", "qe-bob", email="bob@company.test")
    apply_user(kc, options, password="initial-secret")
    writes = len(server.writes)
    for candidate in (
        UserOptions("qe-example", "qe-other", email="bob@company.test"),
        UserOptions("qe-example", "qe-bob", email="different@company.test"),
    ):
        with pytest.raises(KeycloakError):
            apply_user(kc, candidate, password="must-not-be-used")
    assert len(server.writes) == writes


def test_missing_broker_mapper_blocks_grant_assignment(users: tuple[UserServer, Keycloak]) -> None:
    server, kc = users
    server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"] = []
    with pytest.raises(KeycloakError, match="grant transport is incomplete"):
        apply_user(
            kc, UserOptions("qe-example", "qe-bob", groups=("ai-grid-users",)), password="secret"
        )
    assert not server.writes


def test_user_remove_cleans_only_selected_realm_and_is_repeatable(
    users: tuple[UserServer, Keycloak],
) -> None:
    server, kc = users
    options = UserOptions("qe-example", "qe-bob")
    apply_user(kc, options, password="initial-secret")
    assert plan_user_removal(kc, options).actions
    result = remove_user(kc, options)
    assert result["status"] == "removed"
    assert not server.data[COMPANY + "/users"]
    assert remove_user(kc, options)["completed_actions"] == []
    assert COMPANY in server.data and SHARED in server.data


def test_unmanaged_user_requires_explicit_selection(users: tuple[UserServer, Keycloak]) -> None:
    server, kc = users
    options = UserOptions("qe-example", "qe-bob")
    apply_user(kc, options, password="initial-secret")
    server.data[COMPANY + "/users"][0]["attributes"].pop(USER_MARKER.key)
    with pytest.raises(KeycloakError, match="no utility ownership"):
        remove_user(kc, options)
    assert remove_user(kc, options, allow_unmanaged=True)["status"] == "removed"


@pytest.mark.parametrize(
    ("realm", "name"),
    [
        ("master", "qe-bob"),
        ("main", "qe-bob"),
        ("saas", "admin"),
        ("qe-example", "service-account-portal"),
    ],
)
def test_administration_accounts_protected(realm: str, name: str) -> None:
    with pytest.raises(KeycloakError):
        UserOptions(realm, name).validate()


def test_cli_password_audit_and_confirmed_removal(
    users: tuple[UserServer, Keycloak],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server, kc = users
    define(kc, "ai-grid-users")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "secret-admin-token")
    monkeypatch.setenv("AI_GRID_USER_PASSWORD", "super-private-new-user-password")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    client_class = httpx.Client

    def client(**kwargs):
        return client_class(**kwargs, transport=httpx.MockTransport(server.handle))

    monkeypatch.setattr("ai_grid_e2e.connections.httpx.Client", client)
    args = ["user", "qe-bob", "--realm", "qe-example", "--url", BASE, "-o", "json"]
    assert main(["create", *args, "--group", "ai-grid-users", "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "configured"
    created = next(
        body for method, path, body in server.writes if method == "POST" and path.endswith("/users")
    )
    assert created["credentials"][0]["temporary"] is False
    assert "UPDATE_PASSWORD" not in created["requiredActions"]
    assert main(["remove", *args, "--apply"]) == 1  # No unattended confirmation.
    assert server.data[COMPANY + "/users"]
    capsys.readouterr()
    assert main(["remove", *args, "--apply", "--confirm-user", "qe-example/qe-bob"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "removed"
    log = next(Path(".logs").glob("*.log")).read_text()
    assert "super-private-new-user-password" not in log
    records = [json.loads(line) for line in log.splitlines()]
    replay = next(r for r in records if r["event"] == "execution" and "create" in r["replay_argv"])
    assert "--group" in replay["replay_argv"] and "--realm" in replay["replay_argv"]
    assert "AI_GRID_USER_PASSWORD" in replay["replay_argv"]


def test_interactive_user_picker_preview_collects_access_without_password_or_role_prompt(
    users: tuple[UserServer, Keycloak],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server, kc = users
    define(kc, "admins", "research")
    server.writes.clear()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "secret-admin-token")
    monkeypatch.delenv("AI_GRID_USER_PASSWORD", raising=False)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter(["qe-bob", "qe-example", "bob@company.test", "Bob", "Example", "y", "y"])
    monkeypatch.setattr("builtins.input", lambda *args: next(answers))

    def no_password(*args):
        pytest.fail("Preview must not prompt for a user password")

    monkeypatch.setattr("getpass.getpass", no_password)
    client_class = httpx.Client

    def client(**kwargs):
        return client_class(**kwargs, transport=httpx.MockTransport(server.handle))

    monkeypatch.setattr("ai_grid_e2e.connections.httpx.Client", client)
    assert main(["create", "user", "--url", BASE, "-i", "--dry-run", "-o", "json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "preview"
    assert result["maas_roles"] == ["admins"]  # Granted by the chosen admins group.
    assert result["maas_groups"] == ["admins", "research"]
    assert not server.writes


def test_custom_groups_are_independent_and_do_not_infer_admin_role(
    users: tuple[UserServer, Keycloak],
) -> None:
    _, kc = users
    define(kc, "research", "ai-grid-admins")
    options = UserOptions("qe-example", "qe-bob", groups=("research", "ai-grid-admins"))
    assert any("no organization role" in w for w in plan_user(kc, options).warnings)
    result = apply_user(kc, options, password="initial-secret")
    assert result["maas_groups"] == ["ai-grid-admins", "research"]
    assert result["maas_roles"] == []


def test_role_group_without_its_role_mapping_is_refused_before_writes(
    users: tuple[UserServer, Keycloak],
) -> None:
    server, kc = users
    server.data[COMPANY + "/groups"] = [{"id": "admins", "name": "admins"}]
    server.writes.clear()
    with pytest.raises(AgError, match="does not grant the saas-broker 'admins' role"):
        plan_user(kc, UserOptions("qe-example", "qe-bob", groups=("admins",)))
    assert not server.writes


def test_hundreds_of_groups_can_be_assigned_without_extra_groups(
    users: tuple[UserServer, Keycloak],
) -> None:
    _, kc = users
    groups = tuple(f"team-{i:03d}" for i in range(250))
    define(kc, *groups)
    result = apply_user(
        kc, UserOptions("qe-example", "qe-bob", groups=groups), password="initial-secret"
    )
    assert result["maas_groups"] == list(groups)


def test_new_company_has_no_synthetic_group_choices(users: tuple[UserServer, Keycloak]) -> None:
    _, kc = users
    assert discover_user_groups(kc, UserOptions("qe-example", "qe-bob")) == ()


def test_group_discovery_includes_unassigned_company_directory_groups(
    users: tuple[UserServer, Keycloak],
) -> None:
    server, kc = users
    server.data[COMPANY + "/groups"] = [
        {"id": "users", "name": "ai-grid-users"},
        {"id": "admins", "name": "ai-grid-admins"},
    ]
    options = UserOptions("qe-example", "qe-bob")
    assert discover_user_groups(kc, options) == ("ai-grid-admins", "ai-grid-users")
    server.data[COMPANY + "/groups"].append({"id": "new", "name": "new-live-group"})
    assert discover_user_groups(kc, options) == (
        "ai-grid-admins",
        "ai-grid-users",
        "new-live-group",
    )
    assert not server.writes


def test_group_discovery_reads_children_and_excludes_uuid_organization_trees(
    users: tuple[UserServer, Keycloak],
) -> None:
    server, kc = users
    server.data[COMPANY + "/groups"] = [
        {"id": "org", "name": "company", "subGroupCount": 2},
        {
            "id": "foreign",
            "name": "42c3e46f-2477-44d7-a85b-d3b43f6b31fa",
            "subGroupCount": 1,
        },
        {
            "id": "flat-foreign",
            "name": "53d4f57e-3588-55e8-b96c-4ec54a7c42fa/foreign-users",
        },
    ]
    server.data[COMPANY + "/groups/org/children"] = [
        {"id": "users", "name": "ai-grid-users"},
        {"id": "admins", "name": "ai-grid-admins"},
    ]
    server.data[COMPANY + "/groups/foreign/children"] = [{"id": "foreign-user", "name": "users"}]
    assert discover_user_groups(kc, UserOptions("qe-example", "qe-bob")) == (
        "ai-grid-admins",
        "ai-grid-users",
        "company",
    )
    assert not server.writes


def test_directory_discovery_reads_all_root_groups_and_nested_paths(
    users: tuple[UserServer, Keycloak],
) -> None:
    server, kc = users
    names = [f"team-{i:03d}" for i in range(105)]
    server.data[COMPANY + "/groups"] = [{"id": name, "name": name} for name in names]
    server.data[COMPANY + "/groups"].append(
        {"id": "eng", "name": "engineering", "subGroups": [{"id": "inf", "name": "inference"}]}
    )
    assert discover_user_groups(kc, UserOptions("qe-example", "qe-bob")) == tuple(
        sorted([*names, "engineering", "inference"])
    )


@pytest.mark.parametrize(
    "group", ["", "/absolute", "../other", "team//users", "team,other", "team with spaces"]
)
def test_invalid_group_paths_are_rejected_before_writes(
    users: tuple[UserServer, Keycloak],
    group: str,
) -> None:
    server, kc = users
    with pytest.raises(KeycloakError, match="Group names"):
        apply_user(
            kc, UserOptions("qe-example", "qe-bob", groups=(group,)), password="initial-secret"
        )
    assert not server.writes


def test_cli_rejects_abbreviated_flags_and_names_the_missing_password_variable(
    users: tuple[UserServer, Keycloak],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server, kc = users
    define(kc, "users")
    server.writes.clear()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "secret-admin-token")
    monkeypatch.delenv("carol", raising=False)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    client_class = httpx.Client
    monkeypatch.setattr(
        "ai_grid_e2e.connections.httpx.Client",
        lambda **kwargs: client_class(**kwargs, transport=httpx.MockTransport(server.handle)),
    )
    args = ["create", "user", "carol", "--realm", "qe-example", "--url", BASE, "--group", "users"]
    # --password is not a prefix of --password-env: passwords never go on the command line.
    with pytest.raises(SystemExit) as exit_info:
        main([*args, "--password", "carol", "--apply"])
    assert exit_info.value.code == 1
    assert "unrecognized arguments: --password carol" in capsys.readouterr().err
    assert main([*args, "--password-env", "carol", "--apply"]) == 1
    assert (
        "Environment variable 'carol' (--password-env) is not set; "
        "it must hold the new user's initial password."
    ) in capsys.readouterr().err
    assert not server.writes
