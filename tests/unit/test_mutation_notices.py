"""A previewed or declined change says nothing was changed and how to apply it."""

import argparse
import json
from contextlib import contextmanager
from unittest.mock import Mock

import pytest

from ai_grid_e2e import mutations


def emit(value, output):
    print(json.dumps(value))


def run(args, *, confirmation=None, changed=True, reader=None):
    operation = Mock(return_value={"status": "done"})
    mutations.run_mutation(
        args,
        {"status": "preview"},
        apply=operation,
        render=emit,
        replay_arguments=lambda execute: ["remove", "realm", "acme corp"],
        confirmation=confirmation,
        changed=changed,
        reader=reader,
    )
    return operation


def namespace(**values):
    return argparse.Namespace(
        **{"interactive": False, "dry_run": False, "apply": False, "output": "text", **values}
    )


@pytest.mark.parametrize(
    ("confirmation", "expected"),
    [
        (
            mutations.Confirmation("realm", "acme corp", None),
            "Preview only: nothing was changed. To apply, re-run with --apply "
            "--confirm-realm 'acme corp', or with --interactive to type the target at a prompt.",
        ),
        (
            None,
            "Preview only: nothing was changed. To apply, re-run with --apply, "
            "or with --interactive to confirm at a prompt.",
        ),
    ],
)
def test_preview_says_nothing_changed_and_how_to_apply(capsys, confirmation, expected):
    operation = run(namespace(), confirmation=confirmation)
    operation.assert_not_called()
    captured = capsys.readouterr()
    assert expected in captured.err
    assert json.loads(captured.out) == {"status": "preview"}


def test_dry_run_and_declined_prompt_say_nothing_changed(capsys, monkeypatch):
    run(namespace(dry_run=True))
    assert "Dry run: nothing was changed." in capsys.readouterr().err
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    operation = run(namespace(interactive=True), reader=lambda question: "n")
    operation.assert_not_called()
    assert "Not applied: nothing was changed." in capsys.readouterr().err


def test_json_stdout_stays_one_object_and_no_notice_without_changes(capsys):
    run(namespace(output="json"))
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"status": "preview"}
    assert "Preview only" in captured.err
    run(namespace(), changed=False)
    assert "nothing was changed" not in capsys.readouterr().err


def test_applied_change_prints_no_notice(capsys):
    operation = run(namespace(apply=True))
    operation.assert_called_once()
    assert "nothing was changed" not in capsys.readouterr().err


def test_remove_realm_preview_tells_the_user_how_to_delete(monkeypatch, capsys, tmp_path):
    """The reported case: ag remove realm NAME without --apply."""
    import httpx

    from ai_grid_e2e.cli import main
    from ai_grid_e2e.keycloak.company import apply_company_realm
    from ai_grid_e2e.keycloak.realm import RealmOptions
    from ai_grid_e2e.keycloak.transport import Keycloak
    from tests.unit.test_company_realm import BASE, CompanyServer

    monkeypatch.chdir(tmp_path)
    server = CompanyServer()
    with httpx.Client(base_url=BASE + "/", transport=httpx.MockTransport(server.handle)) as http:
        kc = Keycloak(http, token="secret-admin-token")
        apply_company_realm(kc, RealmOptions("qe-example"))

        @contextmanager
        def connection(args):
            yield kc, []

        monkeypatch.setattr("ai_grid_e2e.realm_cli.keycloak_connection", connection)
        server.writes.clear()
        assert main(["remove", "realm", "qe-example", "--url", BASE]) == 0
    err = capsys.readouterr().err
    assert "Preview only: nothing was changed." in err
    assert "--apply --confirm-realm qe-example" in err
    assert not server.writes
