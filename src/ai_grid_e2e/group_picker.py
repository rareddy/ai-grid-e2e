"""Select available tenant groups with one yes/no prompt per group."""

import sys
from collections.abc import Callable

from ai_grid_e2e.keycloak.users import validate_group


def select_groups(catalog: list[str], ask: Callable[[str], str]) -> tuple[str, ...]:
    names = list(dict.fromkeys(catalog))
    for name in names:
        validate_group(name)
    print("AI Grid Tenant User groups", file=sys.stderr)
    if not names:
        print(
            "No groups defined in this company realm. Create one with ag create group first.",
            file=sys.stderr,
        )
        return ()
    for name in names:
        print(f"  - {name}", file=sys.stderr)
    selected = []
    for name in names:
        while True:
            value = ask(f"Assign {name}? [y/N]: ").strip().lower()
            if value in ("", "n", "no"):
                break
            if value in ("y", "yes"):
                selected.append(name)
                break
            print("Enter yes or no.", file=sys.stderr)
    return tuple(sorted(selected))
