"""Reference-IdP library checks for CPA-GIT-13 / RHAI-19925 (P0, Partial, U-CPA).

Offline utility evidence only; no token, live onboarding or UI acceptance claim.
"""

import copy
import json

import httpx
import pytest

from ai_grid_e2e.cli import main
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.groups import GroupOptions, apply_group
from ai_grid_e2e.keycloak.inventory import (
    get_group,
    get_realm,
    get_user,
    list_groups,
    list_realms,
    list_users,
    require_realm,
)
from ai_grid_e2e.keycloak.transport import Keycloak
from ai_grid_e2e.keycloak.users import (
    UserOptions,
    apply_user,
    apply_user_patch,
    plan_user_patch,
)
from ai_grid_e2e.policy import protection_scope
from tests.support.fakes import BASE, COMPANY


@pytest.fixture
def directory(users):
    server, kc = users
    for name in ("research", "engineering", "admins", "users"):
        apply_group(kc, GroupOptions("qe-example", name))
    result = apply_user(
        kc,
        UserOptions("qe-example", "bob", groups=("research",)),
        password="offline-password",
    )
    path = COMPANY + "/users/" + result["user_id"]
    role_path = path + "/role-mappings/clients/broker-id"
    # A direct users role from before groups granted roles, plus an unrelated client role.
    legacy = server.data[COMPANY + "/clients/broker-id/roles/users"]
    server.data[role_path] = [copy.deepcopy(legacy), {"id": "other-role", "name": "unrelated"}]
    server.data[path]["attributes"]["private-sentinel"] = ["never-render"]
    server.data["/admin/realms"] = [
        {"id": "realm-id", "realm": "qe-example", "enabled": True, "private": "never-render"}
    ]
    server.writes.clear()
    server.requests.clear()
    return server, kc, path, role_path


def selected():
    return UserOptions("qe-example", "bob")


def test_direct_patch_replaces_grants_preserves_unrelated_fields_and_is_idempotent(directory):
    server, kc, path, role_path = directory
    before = copy.deepcopy(server.data[path])
    patch = {"enabled": False, "groups": ["engineering", "admins"]}
    plan = plan_user_patch(kc, selected(), patch)
    assert plan.summary() == {
        "realm": "qe-example",
        "user": "bob",
        "fields": ["enabled", "groups"],
        "roles": ["admins"],
        "remove_direct_roles": ["users"],
        "status": "preview",
    }
    assert not server.writes
    assert "never-render" not in repr(plan) + repr(plan.state) + json.dumps(plan.summary())
    patch["groups"].append("research")  # The library retained its own input snapshot.
    assert apply_user_patch(kc, plan)["status"] == "saved"
    assert server.data[path] == {**before, "enabled": False}
    assert {group["name"] for group in server.data[path + "/groups"]} == {"engineering", "admins"}
    assert server.data[role_path] == [{"id": "other-role", "name": "unrelated"}]
    assert set(get_user(kc, "qe-example", "bob")["roles"]) == {"admins", "unrelated"}
    writes = list(server.writes)
    apply_user_patch(kc, plan_user_patch(kc, selected(), plan.patch))
    assert server.writes == writes


def test_empty_grants_clear_only_direct_memberships_and_broker_roles(directory):
    server, kc, path, role_path = directory
    apply_user_patch(kc, plan_user_patch(kc, selected(), {"groups": []}))
    assert not server.data[path + "/groups"]
    assert server.data[role_path] == [{"id": "other-role", "name": "unrelated"}]
    assert server.data[path]["enabled"] is True


@pytest.mark.parametrize("change", ["user", "groups", "roles", "definition"])
def test_preview_changes_are_refused_before_any_write(directory, change):
    server, kc, path, role_path = directory
    plan = plan_user_patch(kc, selected(), {"enabled": False, "groups": []})
    if change == "user":
        server.data[path]["firstName"] = "Changed"
    elif change == "groups":
        server.data[path + "/groups"].clear()
    elif change == "roles":
        server.data[role_path].clear()
    else:
        server.data[COMPANY + "/groups"][0]["name"] = "renamed"
    with pytest.raises(AgError, match="changed after preview"):
        apply_user_patch(kc, plan)
    assert not server.writes


@pytest.mark.parametrize("realm", ["saas", "master", "main", "qe-protected"])
def test_protected_user_patches_stop_before_requests(directory, realm):
    server, kc, _, _ = directory
    with protection_scope({"realms": ("qe-protected",)}):
        with pytest.raises(AgError, match="protected"):
            plan_user_patch(kc, UserOptions(realm, "bob"), {"enabled": False})
    assert not server.requests and not server.writes


def test_protection_is_rechecked_at_apply(directory):
    server, kc, _, _ = directory
    plan = plan_user_patch(kc, selected(), {"enabled": False})
    with protection_scope({"realms": ("qe-example",)}):
        with pytest.raises(AgError, match="protected"):
            apply_user_patch(kc, plan)
    assert not server.writes


@pytest.mark.parametrize(
    "patch",
    [
        None,
        {},
        {"email": "bob@acme.corp"},
        {"enabled": 0},
        {"groups": "research"},
        {"groups": ["research", "research"]},
        {"roles": ["admins"]},
        {"groups": ["unknown"]},
    ],
)
def test_invalid_patch_never_writes(directory, patch):
    server, kc, _, _ = directory
    with pytest.raises(AgError):
        plan_user_patch(kc, selected(), patch)
    assert not server.writes


def test_missing_user_and_different_deployment_are_refused(directory):
    server, kc, _, _ = directory
    with pytest.raises(AgError, match="not found"):
        plan_user_patch(kc, UserOptions("qe-example", "missing"), {"enabled": False})
    plan = plan_user_patch(kc, selected(), {"enabled": False})
    with httpx.Client(base_url="https://other.test") as http:
        with pytest.raises(AgError, match="different Keycloak"):
            apply_user_patch(Keycloak(http, token="offline"), plan)
    assert not server.writes


@pytest.mark.parametrize("field", ["enabled", "groups", "roles"])
def test_failed_readback_is_not_reported_saved_or_retried(directory, field):
    server, kc, path, role_path = directory
    patch = {"enabled": False, "groups": ["engineering"], "roles": ["research"]}
    plan = plan_user_patch(kc, selected(), {"groups" if field == "roles" else field: patch[field]})
    ignored = []

    def handle(request):
        target = request.url.path.removeprefix("/auth")
        affected = {
            "enabled": target == path and request.method == "PUT",
            "groups": "/groups/" in target and request.method == "PUT",
            "roles": target == role_path and request.method == "DELETE",
        }
        if affected[field]:
            ignored.append(request.method)
            return httpx.Response(204)
        return server.handle(request)

    with httpx.Client(base_url=BASE, transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(AgError, match="readback differs"):
            apply_user_patch(Keycloak(http, token="secret-admin-token"), plan)
    assert ignored == ["PUT" if field != "roles" else "DELETE"]


def test_partial_write_failure_is_not_retried_or_rolled_back(directory):
    server, kc, path, role_path = directory
    plan = plan_user_patch(kc, selected(), {"enabled": False, "groups": ["research"]})
    attempts = []

    def handle(request):
        if request.url.path.removeprefix("/auth") == role_path and request.method == "DELETE":
            attempts.append(request.method)
            return httpx.Response(500, text="private-response")
        return server.handle(request)

    with httpx.Client(base_url=BASE, transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(AgError, match="HTTP 500"):
            apply_user_patch(Keycloak(http, token="secret-admin-token"), plan)
    assert attempts == ["DELETE"]
    assert server.data[path]["enabled"] is False


def test_directory_inventory_is_projected_and_get_enriches_without_mutating_source(directory):
    server, kc, path, _ = directory
    before = copy.deepcopy(server.data[path])
    assert get_realm(kc, "qe-example") == list_realms(kc)[0]
    assert get_group(kc, "qe-example", "research") in list_groups(kc, "qe-example")
    user = get_user(kc, "qe-example", "bob")
    assert user["groups"] == ["research"]
    assert set(user["roles"]) == {"users", "unrelated"}
    assert list_users(kc, "qe-example")[0]["username"] == "bob"
    assert "never-render" not in json.dumps([user, list_realms(kc), list_users(kc, "qe-example")])
    assert server.data[path] == before
    assert not server.writes


@pytest.mark.parametrize("resource", ["realm", "user", "group"])
def test_exact_inventory_missing_target_fails_closed(directory, resource):
    server, kc, _, _ = directory
    with pytest.raises(AgError, match="not found"):
        if resource == "realm":
            get_realm(kc, "missing")
        elif resource == "user":
            get_user(kc, "qe-example", "missing")
        else:
            get_group(kc, "qe-example", "missing")
    assert not server.writes


def test_user_inventory_paginates(directory):
    server, kc, _, _ = directory
    server.data[COMPANY + "/users"] = [{"id": str(i), "username": f"user-{i}"} for i in range(205)]
    assert len(list_users(kc, "qe-example")) == 205


def install_cli(directory, monkeypatch, tmp_path):
    server, _, _, _ = directory
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "secret-admin-token")
    client = httpx.Client
    monkeypatch.setattr(
        "ai_grid_e2e.connections.httpx.Client",
        lambda **kwargs: client(transport=httpx.MockTransport(server.handle), **kwargs),
    )


def test_cli_patch_preview_apply_and_inventory_match_library(
    directory, monkeypatch, tmp_path, capsys
):
    server, kc, path, _ = directory
    expected = plan_user_patch(kc, selected(), {"enabled": False}).summary()
    install_cli(directory, monkeypatch, tmp_path)
    command = [
        "patch",
        "user",
        "bob",
        "--realm",
        "qe-example",
        "--url",
        BASE,
        "-p",
        '{"enabled":false}',
        "-o",
        "json",
    ]
    assert main(command) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["kind"] == "user" and preview["name"] == "bob"
    assert {k: v for k, v in preview.items() if k in expected} == expected
    assert not server.writes
    assert main([*command, "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "saved"
    assert server.data[path]["enabled"] is False
    assert main(["get", "user", "bob", "--realm", "qe-example", "--url", BASE, "-o", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == get_user(kc, "qe-example", "bob")


def test_cli_apply_refuses_a_change_during_interactive_preview(
    directory, monkeypatch, tmp_path, capsys
):
    server, _, path, _ = directory
    install_cli(directory, monkeypatch, tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)

    def consent(*_):
        server.data[path]["firstName"] = "Changed during preview"
        return "y"

    monkeypatch.setattr("builtins.input", consent)
    assert (
        main(
            [
                "patch",
                "user",
                "bob",
                "--realm",
                "qe-example",
                "--url",
                BASE,
                "-p",
                '{"enabled":false}',
                "-i",
                "-o",
                "json",
            ]
        )
        == 1
    )
    assert "changed after preview" in capsys.readouterr().err
    assert not server.writes


@pytest.mark.parametrize("resource", ["realm", "group"])
@pytest.mark.parametrize("exact", [False, True])
def test_cli_directory_reads_match_library(
    directory, monkeypatch, tmp_path, capsys, resource, exact
):
    _, kc, _, _ = directory
    name = "qe-example" if resource == "realm" else "research"
    if resource == "realm":
        expected = get_realm(kc, name) if exact else list_realms(kc)
    else:
        expected = get_group(kc, "qe-example", name) if exact else list_groups(kc, "qe-example")
    install_cli(directory, monkeypatch, tmp_path)
    assert (
        main(
            [
                "get" if exact else "list",
                resource,
                *([name] if exact else []),
                *(["--realm", "qe-example"] if resource != "realm" else []),
                "--url",
                BASE,
                "-o",
                "json",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == expected


def test_missing_realm_names_similar_realms_without_writes(directory):
    server, kc, _, _ = directory
    require_realm(kc, "qe-example")
    for check in (require_realm, get_realm):
        with pytest.raises(AgError, match="realm 'qe.example' was not found.*qe-example"):
            check(kc, "qe.example")
    with pytest.raises(AgError, match="realm 'unrelated' was not found\\.$"):
        require_realm(kc, "unrelated")
    assert not server.writes


@pytest.mark.parametrize(
    "command",
    [
        ["list", "users", "--realm", "qe.example"],
        ["create", "user", "carol", "--realm", "qe.example"],
        ["create", "group", "ops", "--realm", "qe.example"],
    ],
)
def test_cli_reports_missing_realm_instead_of_http_404(
    directory, monkeypatch, tmp_path, capsys, command
):
    server, _, _, _ = directory
    install_cli(directory, monkeypatch, tmp_path)
    assert main([*command, "--url", BASE]) == 1
    error = capsys.readouterr().err
    assert "Keycloak realm 'qe.example' was not found. Similar realms: qe-example." in error
    assert "HTTP 404" not in error
    assert not server.writes


def test_realm_table_shows_name_column_and_omits_unprojected_fields(
    directory, monkeypatch, tmp_path, capsys
):
    install_cli(directory, monkeypatch, tmp_path)
    assert main(["list", "realms", "--url", BASE]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ["NAME", "ID", "ENABLED", "DISPLAY", "NAME"]
    assert lines[1].split() == ["qe-example", "realm-id", "True", "-"]
    assert "never-render" not in "\n".join(lines)
