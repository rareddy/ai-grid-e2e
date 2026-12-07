"""Every command shares the kubectl-style output options (docs/cli/common-options.md)."""

import argparse
import json

import pytest

from ai_grid_e2e.cli import main, parser, subcommands
from ai_grid_e2e.errors import NotFoundError
from ai_grid_e2e.rendering import OUTPUT_FORMATS, print_items


def commands():
    for verb, command in subcommands(parser()).items():
        kinds = subcommands(command)
        for kind, leaf in kinds.items() if kinds else [("", command)]:
            yield verb, kind, leaf


def option(command: argparse.ArgumentParser, flag: str) -> argparse.Action | None:
    return next((a for a in command._actions if flag in a.option_strings), None)


@pytest.mark.parametrize(("verb", "kind", "command"), list(commands()))
def test_every_command_but_query_offers_all_formats(verb, kind, command):
    output = option(command, "-o")
    if verb == "query":
        assert output is None  # OpenAI-compatible JSON is its only output.
        return
    assert output is not None and tuple(output.choices) == OUTPUT_FORMATS
    assert output.default == "text"
    assert (option(command, "--ignore-not-found") is not None) == (
        verb in ("remove", "undeploy", "logout")
    )


COLUMNS = (("NAME", lambda item: item["id"]), ("TAGS", lambda item: item.get("tags")))
ITEMS = [{"id": "b", "tags": ["x", "y"]}, {"id": "a"}]


def show(output, exact=None, items=ITEMS):
    print_items(items, output, kind="thing", columns=COLUMNS, name=lambda i: i["id"], exact=exact)


def test_text_is_a_sorted_table_and_documents_keep_server_order(capsys):
    show("text")
    assert capsys.readouterr().out.splitlines() == ["NAME  TAGS", "a     -", "b     x, y"]
    show("name")
    assert capsys.readouterr().out == "thing/a\nthing/b\n"
    show("json")
    assert json.loads(capsys.readouterr().out) == ITEMS


def test_exact_get_is_one_object_and_missing_is_not_found(capsys):
    show("json", exact="a", items=[ITEMS[1]])
    assert json.loads(capsys.readouterr().out) == {"id": "a"}
    with pytest.raises(NotFoundError, match='thing "zz" not found'):
        show("json", exact="zz", items=[])


def test_empty_list_reports_on_stderr_only(capsys):
    show("text", items=[])
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == "No resources found.\n"


def test_invalid_command_line_exits_one_like_kubectl(capsys):
    with pytest.raises(SystemExit) as raised:
        main(["get", "bogus"])
    assert raised.value.code == 1
