"""Offline documentation contract checks, not live product acceptance."""

import argparse
import io
import re
from pathlib import Path

import pytest

from ai_grid_e2e import cli_reference
from ai_grid_e2e.cli import parser
from ai_grid_e2e.cli_reference_data import COMMANDS
from ai_grid_e2e.resource_files import document_arguments

ROOT = Path(__file__).resolve().parents[2]


def test_committed_reference_is_current() -> None:
    assert cli_reference.synchronize(ROOT / "docs/cli", cli_reference.pages(), check=True) == []


def test_all_commands_aliases_and_examples_are_covered() -> None:
    root = parser()
    inventory = list(cli_reference.commands(root))
    assert {c.path for c in inventory} == COMMANDS.keys()
    assert len({c.filename for c in inventory}) == len(inventory)
    for verb, resource in (("get", "model"), ("list", "models")):
        command = next(c for c in inventory if c.path == (verb, resource))
        assert command.aliases == (("models",) if verb == "get" else ("model",))
    # pages() validates every reviewed example using parse_args, without dispatch.
    generated = cli_reference.pages(root)
    assert "ag get model [--as {tenant,provider}]" in generated["ag-get-model.md"]
    assert "Also works as `ag list model`." in generated["ag-list-models.md"]


def test_generated_links_resolve() -> None:
    directory = ROOT / "docs/cli"
    for name, content in cli_reference.pages().items():
        for target in re.findall(r"\]\(([^)]+)\)", content):
            assert not target.startswith(("/", "http")), (name, target)
            assert (directory / target.split("#")[0]).is_file(), (name, target)


def test_parser_drift_changes_reference() -> None:
    root = parser()
    original = cli_reference.pages(root)
    command = next(c for c in cli_reference.commands(root) if c.path == ("query",))
    command.parser.add_argument("--new-option", type=int, default=42, help="New inference option")
    changed = cli_reference.pages(root)
    assert original["ag-query.md"] != changed["ag-query.md"]
    row = "| `--new-option NEW_OPTION` | New inference option. Default: `42`. |"
    assert row in changed["ag-query.md"]
    command.parser.set_defaults(new_option=99)
    assert "Default: `99`." in cli_reference.pages(root)["ag-query.md"]


def test_new_commands_require_reviewed_metadata() -> None:
    root = parser()
    verbs = next(a for a in root._actions if isinstance(a, argparse._SubParsersAction))
    verbs.add_parser("unreviewed-command")
    with pytest.raises(ValueError, match="Update CLI reference metadata.*unreviewed-command"):
        cli_reference.pages(root)


def test_new_options_require_description() -> None:
    root = parser()
    command = next(c for c in cli_reference.commands(root) if c.path == ("query",))
    command.parser.add_argument("--unreviewed-option")
    with pytest.raises(ValueError, match="Missing option description.*unreviewed_option"):
        cli_reference.pages(root)


def test_check_is_read_only_and_detects_missing_stale_and_obsolete_pages(tmp_path: Path) -> None:
    expected = {"README.md": cli_reference.HEADER + "\nnew\n", "ag-query.md": "query\n"}
    index = tmp_path / "README.md"
    index.write_text("old\n")
    obsolete = tmp_path / "ag-old.md"
    obsolete.write_text(cli_reference.HEADER + "\nobsolete\n")
    manual = tmp_path / "manual.md"
    manual.write_text("Handwritten guide.\n")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert set(cli_reference.synchronize(tmp_path, expected, check=True)) == {
        "README.md",
        "ag-query.md",
        "ag-old.md",
    }
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before
    cli_reference.synchronize(tmp_path, expected, check=False)
    assert not obsolete.exists()
    assert manual.read_text() == "Handwritten guide.\n"
    assert cli_reference.synchronize(tmp_path, expected, check=True) == []


def test_generation_does_not_access_configuration_credentials_or_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ai_grid_e2e.environment import Environment

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Reference generation must remain offline and independent of private state")

    monkeypatch.setattr(Environment, "load", forbidden)
    monkeypatch.setattr("httpx.Client", forbidden)
    monkeypatch.setattr("subprocess.run", forbidden)
    monkeypatch.setattr("builtins.input", forbidden)
    monkeypatch.setattr("getpass.getpass", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    monkeypatch.setenv("COLUMNS", "40")
    narrow = cli_reference.pages()
    monkeypatch.setenv("COLUMNS", "200")
    assert cli_reference.pages() == narrow


def test_check_exit_status(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["--output-dir", str(tmp_path)]
    assert cli_reference.main([*argv, "--check"]) == 1
    assert not list(tmp_path.iterdir())
    assert "is stale" in capsys.readouterr().err
    assert cli_reference.main(argv) == 0
    assert cli_reference.main([*argv, "--check"]) == 0


def test_resource_file_examples_parse_without_live_access(monkeypatch: pytest.MonkeyPatch) -> None:
    import yaml

    generated = cli_reference.pages()
    count = 0
    for path, reference in COMMANDS.items():
        if reference.manifest is None:
            continue
        count += 1
        monkeypatch.setattr("sys.stdin", io.StringIO(yaml.safe_dump(reference.manifest)))
        root = parser()
        argv = document_arguments(root, [path[0], *reference.manifest_options, "-f", "-"])
        args = root.parse_args(argv)
        assert not args.interactive
        page = generated["ag-" + "-".join(path) + ".md"]
        assert "## From a YAML file" in page
        assert yaml.safe_dump(reference.manifest, sort_keys=False).rstrip() in page
        if path[0] in ("create", "remove", "deploy", "undeploy", "patch"):
            assert args.dry_run and not args.apply
    assert count > 20


def test_non_resource_commands_have_no_file_examples() -> None:
    for path in (("login",), ("logout",), ("query",), ("list", "models"), ("get", "usage")):
        reference = COMMANDS[path]
        assert reference.manifest is None
