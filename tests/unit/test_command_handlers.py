"""Every parsed command reaches a handler: the registry and the parser cannot drift."""

import argparse
from importlib import import_module

from ai_grid_e2e.cli import parser
from ai_grid_e2e.command_handlers import HANDLERS


def kinds(command: argparse.ArgumentParser) -> set[str]:
    found = {command.get_default("kind")} - {None}
    for action in command._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub in action.choices.values():
                found |= kinds(sub)
    return found


def test_every_command_kind_has_a_callable_handler():
    registered = kinds(parser())
    assert registered and registered <= set(HANDLERS)
    for module, function in HANDLERS.values():
        assert callable(getattr(import_module("ai_grid_e2e." + module), function))
