"""One CLI mutation sequence: preview, explicit consent, replay, apply and output.

Domain adapters supply an already computed plan summary and guarded operation.
This module never authenticates or chooses a product identity.
"""

import argparse
import shlex
import sys
from collections.abc import Callable
from contextlib import redirect_stdout
from dataclasses import dataclass
from typing import Any

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.errors import AgError

Summary = dict[str, Any]
Renderer = Callable[[Summary, str], None]


@dataclass(frozen=True)
class Confirmation:
    resource: str
    target: str
    supplied: str | None


def confirm_target(
    confirmation: Confirmation, *, interactive: bool, reader: Callable[[str], str] | None = None
) -> str:
    """Audit every consent result, including wrong/missing unattended confirmation."""
    value = confirmation.supplied
    source = "flag"
    if value is None:
        source = "terminal" if interactive and sys.stdin.isatty() else "missing"
        if source == "terminal":
            question = f"Type {confirmation.resource} target '{confirmation.target}' to confirm: "
            if reader is None:
                print(question, end="", file=sys.stderr, flush=True)
                value = input()
            else:
                value = reader(question)
    accepted = value == confirmation.target
    event(
        "deletion_confirmation",
        resource=confirmation.resource,
        target=confirmation.target,
        source=source,
        accepted=accepted,
    )
    if not accepted:
        flag = "--confirm-" + confirmation.resource
        raise AgError(
            f"Destructive operation requires confirmation: {flag} with exact target "
            f"{confirmation.target}, or --interactive for the typed prompt."
        )
    return confirmation.target


def not_applied_notice(
    args: argparse.Namespace, confirmation: Confirmation | None, *, declined: bool
) -> str:
    """Say plainly that nothing changed and, for a preview, how to apply it."""
    if args.dry_run:
        return "Dry run: nothing was changed."
    if declined:
        return "Not applied: nothing was changed."
    flags = "--apply"
    if confirmation is not None:
        flags += f" --confirm-{confirmation.resource} {shlex.quote(confirmation.target)}"
    prompt = "type the target" if confirmation is not None else "confirm"
    return (
        f"Preview only: nothing was changed. To apply, re-run with {flags}, "
        f"or with --interactive to {prompt} at a prompt."
    )


def run_mutation(
    args: argparse.Namespace,
    summary: Summary,
    *,
    apply: Callable[[], Summary],
    replay_arguments: Callable[[bool], list[str]],
    render: Renderer,
    confirmation: Confirmation | None = None,
    changed: bool = True,
    question: str = "Apply these changes?",
    reader: Callable[[str], str] | None = None,
    target: Summary | None = None,
    before_apply: Callable[[], None] | None = None,
) -> None:
    """JSON stdout is exactly one final object; dry-run never prompts or writes.

    Destructive interactive consent is the exact-target prompt. Ordinary changes
    use yes/no. A replay always omits consent so replaying requires fresh approval.
    """
    args = invocation(args)
    requested = not args.dry_run and (args.apply or args.interactive and changed)
    deferred = args.output == "json" and requested
    event("mutation_plan", summary=summary)
    if deferred:
        with redirect_stdout(sys.stderr):
            render(summary, "text")
    else:
        render(summary, args.output)
    execute = bool(args.apply and not args.dry_run)
    if requested and confirmation is not None and changed:
        confirm_target(confirmation, interactive=args.interactive, reader=reader)
        execute = True
    elif requested and not execute:
        # Imported here to keep compatibility prompt helpers dependent on this
        # module in one direction only.
        from ai_grid_e2e.cli_support import ask_yes_no

        execute = ask_yes_no(question, reader)
    event(
        "execution",
        apply=execute,
        target=target or {},
        **replay(replay_arguments(execute), omit_confirmations=True),
    )
    if execute:
        if before_apply is not None:
            before_apply()
        result = apply()
        render(result, args.output)
    else:
        if deferred:
            render(summary, args.output)
        if changed:
            print(not_applied_notice(args, confirmation, declined=requested), file=sys.stderr)
