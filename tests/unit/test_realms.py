"""Offline contract checks for realm create/preview/retry and removal without a live Keycloak."""

import copy
import json
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e.cli import main
from ai_grid_e2e.keycloak.realm import RealmOptions, apply_realm, plan_realm
from ai_grid_e2e.keycloak.removal import plan_removal, remove_realm
from ai_grid_e2e.keycloak.transport import Keycloak, KeycloakError
from tests.support.fakes import Server

BASE = "https://keycloak.test/auth"
COMPANY = "/admin/realms/qe-example"
SHARED = "/admin/realms/saas"


def test_plain_realm_create_and_retry(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    options = RealmOptions("qe-example")
    assert plan_realm(kc, options).actions == ["Create company realm qe-example"]
    assert not server.writes
    assert apply_realm(kc, options)["status"] == "configured"
    assert len(server.writes) == 1
    assert apply_realm(kc, options)["actions"] == []
    assert len(server.writes) == 1


@pytest.mark.parametrize("name", ["master", "saas", "../other", "", "a/b"])
def test_protected_and_invalid_realms_are_rejected(name: str) -> None:
    with pytest.raises(KeycloakError):
        RealmOptions(name).validate()


def test_plain_realm_cleanup(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    shared_before = copy.deepcopy(server.data)
    apply_realm(kc, RealmOptions("qe-example"))
    assert len(plan_removal(kc, "qe-example").actions) == 1
    assert remove_realm(kc, "qe-example")["status"] == "removed"
    assert server.data == shared_before


def test_removal_refuses_untracked_realm(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    server.data[COMPANY] = {"realm": "qe-example"}
    with pytest.raises(KeycloakError, match="no utility ownership"):
        remove_realm(kc, "qe-example")
    assert server.writes == []
    assert remove_realm(kc, "qe-example", allow_unmanaged=True)["status"] == "removed"


def test_provider_using_realm_blocks_deletion(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    apply_realm(kc, RealmOptions("qe-example"))
    server.data[SHARED + "/identity-provider/instances"].append(
        {"alias": "other", "config": {"issuer": BASE + "/realms/qe-example"}}
    )
    writes = len(server.writes)
    with pytest.raises(KeycloakError, match="An IdP still uses this realm"):
        remove_realm(kc, "qe-example")
    assert len(server.writes) == writes


@pytest.mark.parametrize(
    "name", ["main", "master", "saas", "grid-tenant-1-idp", "grid-tenant-2-idp"]
)
@pytest.mark.parametrize("allow_unmanaged", [False, True])
def test_remove_protects_grid_realms(
    environment: tuple[Server, Keycloak], name: str, allow_unmanaged: bool
) -> None:
    server, kc = environment
    with pytest.raises(KeycloakError):
        remove_realm(kc, name, allow_unmanaged=allow_unmanaged)
    assert server.writes == []


@pytest.mark.parametrize(
    ("terminal", "answer", "flags", "expected"),
    [
        (False, None, [], 1),
        (False, None, ["--confirm-realm", "wrong-realm"], 1),
        (False, None, ["--confirm-realm", "qe-example"], 0),
        (True, "wrong-realm", [], 1),
        (True, "qe-example", [], 1),
        (True, "qe-example", ["--interactive"], 0),
    ],
)
def test_cli_deletion_requires_exact_realm_confirmation(
    environment: tuple[Server, Keycloak],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    terminal: bool,
    answer: str | None,
    flags: list[str],
    expected: int,
) -> None:
    server, kc = environment
    apply_realm(kc, RealmOptions("qe-example"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "secret-admin-token")
    monkeypatch.setattr("sys.stdin.isatty", lambda: terminal)
    monkeypatch.setattr("builtins.input", lambda *_: answer)
    client_class = httpx.Client

    def client(**kwargs):
        return client_class(**kwargs, transport=httpx.MockTransport(server.handle))

    monkeypatch.setattr("ai_grid_e2e.connections.httpx.Client", client)
    args = ["remove", "realm", "qe-example", "--url", BASE, "-o", "json", *flags]
    if "--interactive" not in flags:
        args.append("--apply")
    assert main(args) == expected
    captured = capsys.readouterr()
    if expected == 0:
        assert COMPANY not in server.data
        assert json.loads(captured.out)["status"] == "removed"
        records = [
            json.loads(line)
            for path in Path(".logs").glob("*.log")
            for line in path.read_text().splitlines()
        ]
        confirmation = next(r for r in records if r["event"] == "deletion_confirmation")
        assert confirmation["accepted"] is True
        execution = next(r for r in records if r["event"] == "execution")
        assert "--confirm-realm" not in execution["replay_argv"]
    else:
        assert COMPANY in server.data
        assert not any(method == "DELETE" for method, _, _ in server.writes)
