"""Small shared renderer for native metadata and mutation summaries."""

import json
from collections.abc import Iterable, Sequence
from typing import Any, TextIO


def table(
    rows: Iterable[Sequence[object]],
    headers: Sequence[str],
    *,
    empty: str = "No resources found.",
    stream: TextIO | None = None,
) -> None:
    """Render all rows, flatten embedded line breaks, and leave the last column unpadded."""
    values = [[" ".join(str(cell).splitlines()) for cell in row] for row in rows]
    if not values:
        print(empty, file=stream)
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


def render(value: Any, output: str, *, stream: TextIO | None = None) -> None:
    if output == "json":
        print(json.dumps(value, indent=2), file=stream)
        return
    if isinstance(value, list):
        if not value:
            print("No resources found.", file=stream)
            return
        columns = list(
            dict.fromkeys(
                k
                for item in value
                if isinstance(item, dict)
                for k in item
                if k in {"id", "name", "username", "email", "enabled", "state"}
            )
        )
        if not columns:
            columns = ["id"]
        rows = []
        for item in value:
            rows.append([str(item.get(k, item.get("metadata", {}).get(k, "-"))) for k in columns])
        table(rows, [k.upper() for k in columns], stream=stream)
    elif isinstance(value, dict):
        for key, item in value.items():
            print(
                f"{key}: {json.dumps(item) if isinstance(item, (dict, list)) else item}",
                file=stream,
            )
    else:
        print(value, file=stream)
