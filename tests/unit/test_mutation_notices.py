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
        resource="realm",
        name="acme corp",
        replay_arguments=lambda execute: ["create", "realm", "acme corp"],
        confirmation=confirmation,
        changed=changed,
        reader=reader,
    )
    return operation


def namespace(**values):
    return argparse.Namespace(
        **{
            "verb": "create",
            "interactive": False,
            "dry_run": False,
            "apply": False,
            "output": "text",
            **values,
        }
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
    header, body = captured.out.splitlines()
    assert header == "realm/acme corp (preview)"
    assert json.loads(body)["status"] == "preview"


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
    assert json.loads(captured.out)["result"] == "preview"
    assert "Preview only" in captured.err
    run(namespace(), changed=False)
    assert "nothing was changed" not in capsys.readouterr().err


def test_applied_change_prints_no_notice(capsys):
    operation = run(namespace(apply=True))
    operation.assert_called_once()
    captured = capsys.readouterr()
    assert "nothing was changed" not in captured.err
    assert captured.out == "realm/acme corp created\n"


@pytest.mark.parametrize("output", ["text", "name", "json", "yaml"])
def test_apply_writes_only_the_result_to_stdout(capsys, output):
    run(namespace(apply=True, output=output))
    out = capsys.readouterr().out
    if output == "text":
        assert out == "realm/acme corp created\n"
    elif output == "name":
        assert out == "realm/acme corp\n"
    else:
        import yaml

        document = json.loads(out) if output == "json" else yaml.safe_load(out)
        assert document["result"] == "created" and document["changed"] is True
        assert document["dry_run"] is False and document["status"] == "done"


def test_unchanged_create_reports_unchanged(capsys):
    operation = Mock(return_value={"status": "unchanged"})
    mutations.run_mutation(
        namespace(apply=True, output="json"),
        {"status": "preview", "actions": []},
        apply=operation,
        render=emit,
        resource="realm",
        name="acme corp",
        replay_arguments=lambda execute: [],
        changed=False,
    )
    document = json.loads(capsys.readouterr().out)
    assert document["result"] == "unchanged" and document["changed"] is False


@pytest.mark.parametrize("ignore", [False, True])
def test_removing_a_missing_target_is_not_found_unless_ignored(capsys, ignore):
    from ai_grid_e2e.errors import NotFoundError

    args = namespace(verb="remove", apply=True, output="json", ignore_not_found=ignore)
    if not ignore:
        with pytest.raises(NotFoundError, match='realm "acme corp" not found'):
            run(args, changed=False)
        assert capsys.readouterr().out == ""
        return
    operation = run(args, changed=False)
    operation.assert_not_called()
    document = json.loads(capsys.readouterr().out)
    assert document["result"] == "not-found" and document["changed"] is False


def test_existing_create_with_changes_is_configured(capsys):
    mutations.run_mutation(
        namespace(apply=True),
        {"status": "preview"},
        apply=Mock(return_value={"status": "configured"}),
        render=emit,
        resource="user",
        name="alice",
        existed=True,
        replay_arguments=lambda execute: [],
    )
    assert capsys.readouterr().out == "user/alice configured\n"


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
