"""kubectl-style CLI output shared by every command (CLI layer only).

Contract (see docs/automation.md#output-and-exit-codes):

- stdout carries only the result: a table, or exactly one ``-o json``/``-o yaml``
  document, or ``KIND/NAME`` lines for ``-o name``.
- Prompts, previews shown before applying, notices, warnings and errors go to stderr.
- An empty list prints ``No resources found.`` on stderr and is still a success.
- ``get NAME`` renders the single object, never a one-item list.
"""

import json
import sys
from collections.abc import Callable, Iterable, Sequence
from typing import Any, TextIO

import yaml

OUTPUT_FORMATS = ("text", "json", "yaml", "name")
DOCUMENT_FORMATS = ("json", "yaml")
NO_RESOURCES = "No resources found."

Column = tuple[str, Callable[[dict[str, Any]], object]]


def dump(value: Any, output: str, *, stream: TextIO | None = None) -> None:
    """Exactly one machine-readable document."""
    if output == "yaml":
        print(yaml.safe_dump(value, sort_keys=False, allow_unicode=True).rstrip("\n"), file=stream)
    else:
        print(json.dumps(value, indent=2), file=stream)


def notice(message: str) -> None:
    print(message, file=sys.stderr)


def warn(warnings: Iterable[str]) -> None:
    for warning in warnings:
        print(f"Warning: {warning}", file=sys.stderr)


def table(
    rows: Iterable[Sequence[object]],
    headers: Sequence[str],
    *,
    stream: TextIO | None = None,
) -> None:
    """Render all rows, flatten embedded line breaks, and leave the last column unpadded."""
    values = [[" ".join(str(cell).splitlines()) for cell in row] for row in rows]
    if not values:
        notice(NO_RESOURCES)
        return
    values.insert(0, list(headers))
    widths = [max(len(row[i]) for row in values) for i in range(len(headers) - 1)]
    for row in values:
        print(
            "  ".join(
                cell.ljust(widths[i]) if i < len(widths) else cell for i, cell in enumerate(row)
            ).rstrip(),
            file=stream,
        )


def cell(value: object) -> str:
    """Table cell text: lists are comma-joined, missing values are ``-``."""
    if value is None or value == "" or value == []:
        return "-"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    return str(value)


def print_items(
    items: Sequence[dict[str, Any]],
    output: str,
    *,
    kind: str,
    columns: Sequence[Column],
    name: Callable[[dict[str, Any]], object],
    exact: str | None = None,
) -> None:
    """One read result in the selected format; text and names are sorted by name.

    ``exact`` is the NAME of ``get KIND NAME``: it must match one object, rendered
    on its own (never as a one-item list); no match is NotFound (exit 1).
    """
    from ai_grid_e2e.errors import ContractError, NotFoundError

    if exact is not None:
        if not items:
            raise NotFoundError(f'{kind} "{exact}" not found.')
        if len(items) != 1:
            raise ContractError(f'{kind} "{exact}" matched more than one resource.')
    if output in DOCUMENT_FORMATS:
        # Documents keep the server's order and fields.
        dump(items[0] if exact is not None else list(items), output)
        return
    ordered = sorted(items, key=lambda item: str(name(item)))
    if output == "name":
        for item in ordered:
            print(f"{kind}/{name(item)}")
    else:
        table(
            [[cell(read(item)) for _, read in columns] for item in ordered],
            [header for header, _ in columns],
        )
