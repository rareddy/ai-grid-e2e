"""Parser metadata for sanitized command replay; resource clients do not import this."""

import argparse
from collections.abc import Callable
from functools import lru_cache
from typing import Any

from ai_grid_e2e.audit import register_audit_options


class AuditParser(argparse.ArgumentParser):
    """Every option declares its audit shape at registration; bodies opt out.

    Long options must be spelled in full: a prefix such as ``--password`` would silently
    select ``--password-env``. Subcommand parsers inherit this class and setting.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def add_argument(self, *args: Any, **kwargs: Any) -> argparse.Action:
        policy = kwargs.pop("audit", None)
        action = super().add_argument(*args, **kwargs)
        action.audit_policy = policy or ("flag" if action.nargs == 0 else "value")  # type: ignore[attr-defined]
        return action


_parser_factory: Callable[[], argparse.ArgumentParser] | None = None


def register_parser_factory(factory: Callable[[], argparse.ArgumentParser]) -> None:
    global _parser_factory
    _parser_factory = factory
    audit_option_policies.cache_clear()
    register_audit_options(audit_option_policies)


@lru_cache(maxsize=1)
def audit_option_policies() -> dict[str, str]:
    if _parser_factory is None:
        return {}  # Library-only use has no CLI vocabulary; fail closed.
    result: dict[str, str] = {}
    seen: set[int] = set()

    def visit(parser: argparse.ArgumentParser) -> None:
        if id(parser) in seen:
            return
        seen.add(id(parser))
        for action in parser._actions:
            for flag in action.option_strings:
                policy = getattr(action, "audit_policy", "flag" if action.nargs == 0 else "value")
                if flag in result and result[flag] != policy:
                    raise ValueError("Conflicting audit policies for a CLI option.")
                result[flag] = policy
            if isinstance(action, argparse._SubParsersAction):
                for child in action.choices.values():
                    visit(child)

    visit(_parser_factory())
    return result
