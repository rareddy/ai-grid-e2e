"""Audit outcomes, replay inputs, and secrets through the real CLI boundary."""

import json
import stat
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from ai_grid_e2e.audit import Audit, AuditError, active, safe_argv
from ai_grid_e2e.cli import main
from ai_grid_e2e.cluster_discovery import ClusterAccess
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak import discovery
from ai_grid_e2e.keycloak.transport import Keycloak


@pytest.fixture(autouse=True)
def private_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("AG_AUDIT_DIR", raising=False)
    monkeypatch.delenv("AG_SESSION_ID", raising=False)


def entries() -> list[dict]:
    return [
        json.loads(line)
        for path in Path(".logs").glob("*.log")
        for line in path.read_text().splitlines()
    ]


def test_logs_append_with_session_ids_and_private_permissions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AG_SESSION_ID", "onboarding-session")
    for _ in range(2):
        assert main(["create", "realm", "qe-example"]) == 1
    records = entries()
    assert len([r for r in records if r["event"] == "command_start"]) == 2
    assert {r["session_id"] for r in records} == {"onboarding-session"}
    assert len({r["command_id"] for r in records}) == 2
    assert all(r["exit_code"] == 1 for r in records if r["event"] == "command_end")
    path = next(Path(".logs").glob("*.log"))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert not Path(".config").exists()


def test_interactive_inputs_become_noninteractive_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "super-private-admin-token")
    client_class = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="private-response-not-logged")

    def client(**kwargs):
        return client_class(**kwargs, transport=httpx.MockTransport(handler))

    with (
        patch("sys.stdin.isatty", return_value=True),
        patch("builtins.input", side_effect=["qe-replay", "n"]),
        patch("ai_grid_e2e.connections.httpx.Client", side_effect=client),
    ):
        assert main(["create", "realm", "-i", "--url", "https://keycloak.test", "--dry-run"]) == 0
    execution = next(r for r in entries() if r["event"] == "execution")
    assert execution["replay_argv"][:4] == ["ag", "create", "realm", "qe-replay"]
    assert "--dry-run" in execution["replay_argv"]
    assert "-i" not in execution["replay_argv"]
    assert "AI_GRID_KEYCLOAK_TOKEN" in execution["replay_argv"]
    text = next(Path(".logs").glob("*.log")).read_text()
    assert "super-private-admin-token" not in text
    assert "private-response-not-logged" not in text
    assert any(r["event"] == "api_response" and r["status_code"] == 404 for r in entries())


def test_parse_failures_and_help_are_audited() -> None:
    with pytest.raises(SystemExit) as error:
        main(["--password=do-not-save-this"])
    assert error.value.code == 1
    assert entries()[-1]["exit_code"] == 1
    with pytest.raises(SystemExit) as error:
        main(["--help"])
    assert error.value.code == 0
    assert entries()[-1]["exit_code"] == 0
    assert "do-not-save-this" not in next(Path(".logs").glob("*.log")).read_text()


def test_credential_url_and_unknown_options_are_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_PASSWORD", "secret-password")
    text = json.dumps(
        safe_argv(
            [
                "create",
                "realm",
                "qe-example",
                "--url",
                "https://admin:secret@keycloak.test/?token=secret#secret",
                "--password",
                "secret-password",
                "--token=secret-token",
            ]
        )
    )
    assert "secret" not in text
    assert "https://keycloak.test/" in text


def test_internal_oc_commands_are_logged_without_output() -> None:
    audit = Audit()
    token = active.set(audit)
    try:
        with patch("subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "private-secret-content"
            assert (
                discovery.oc(["get", "secret", "keycloak-secrets"], ClusterAccess("hub", "hub"))
                == "private-secret-content"
            )
    finally:
        active.reset(token)
        audit.close()
    records = entries()
    assert records[0]["argv"] == ["oc", "--context", "hub", "get", "secret", "keycloak-secrets"]
    assert records[-1]["exit_code"] == 0
    assert "private-secret-content" not in json.dumps(records)


def test_log_failure_prevents_command_execution() -> None:
    with (
        patch("ai_grid_e2e.cli.Audit", side_effect=AuditError("Cannot open private audit log")),
        patch("ai_grid_e2e.cli.realm_command") as command,
    ):
        assert main(["create", "realm", "qe-example", "--apply"]) == 1
    command.assert_not_called()


def test_api_attempt_and_failure_logged_without_bodies() -> None:
    audit = Audit()
    token = active.set(audit)
    try:
        with httpx.Client(
            base_url="https://keycloak.test",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(201, json={"secret": "private-response"})
            ),
        ) as http:
            kc = Keycloak(http, token="private-token")
            kc.api("/admin/realms", "POST", {"secret": "private-request"})
    finally:
        active.reset(token)
        audit.close()
    records = entries()
    assert [r["event"] for r in records] == ["api_request", "api_response"]
    assert records[-1]["status_code"] == 201
    assert "private-" not in json.dumps(records)


def test_plain_realm_replay_uses_only_current_parser_flags(tmp_path, monkeypatch):
    from ai_grid_e2e.cli import collect, parser, replay_arguments

    monkeypatch.chdir(tmp_path)
    args = parser().parse_args(["create", "realm", "qe-company", "--url", "https://keycloak.test"])
    args.original_kubeconfig = None
    replay_args = replay_arguments(args, collect(args), apply=False)
    parsed = parser().parse_args(replay_args)
    assert parsed.name == "qe-company" and parsed.dry_run
    assert "--app-client" not in replay_args and "--connect-to-grid" not in replay_args


def test_failed_oc_command_names_operation_context_and_hint_without_stderr() -> None:
    with patch("subprocess.run") as run:
        run.return_value.returncode = 1
        run.return_value.stderr = "error: an error on the server (private-detail)"
        with pytest.raises(AgError) as raised:
            discovery.oc(
                [
                    "get",
                    "route",
                    "ai-grid-provider-console",
                    "-n",
                    "ai-grid-provider-console",
                    "-o",
                    "json",
                    "--request-timeout=30s",
                ],
                ClusterAccess("hub", "hub"),
            )
    message = str(raised.value)
    assert message.startswith("Cluster command failed (unknown) on context hub: ")
    assert "oc get route ai-grid-provider-console in namespace ai-grid-provider-console" in message
    assert "retry if the cluster was briefly unreachable" in message
    assert "private-detail" not in message and "json" not in message


def test_timed_out_oc_command_suggests_retry() -> None:
    with patch("subprocess.run") as run:
        run.return_value.returncode = 1
        run.return_value.stderr = "Unable to connect to the server: i/o timeout"
        with pytest.raises(AgError, match=r"\(timeout\) on context hub: oc get route x; .*retry"):
            discovery.oc(["get", "route", "x"], ClusterAccess("hub", "hub"))
