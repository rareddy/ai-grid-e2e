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


VERB_RESULTS = {
    "create": "created",
    "deploy": "deployed",
    "patch": "patched",
    "remove": "removed",
    "undeploy": "undeployed",
}
REMOVAL_VERBS = frozenset({"remove", "undeploy"})
UNCHANGED_STATUSES = frozenset({"unchanged", "absent", "absent-or-inaccessible"})
# Essential facts printed after the KIND/NAME line in text output.
TEXT_DETAILS = (
    ("secret_file", "Secret file"),
    ("broker_secret", "CPA broker Secret"),
    ("idp_config_file", "Organization IdP config (ag create organization --idp-config-file)"),
)


def document(
    summary: Summary, *, resource: str, name: str, result: str, changed: bool, dry_run: bool
) -> Summary:
    """CLI result fields first, then the operation's own summary fields."""
    head = {
        "kind": resource,
        "name": name,
        "result": result,
        "changed": changed,
        "dry_run": dry_run,
    }
    return {**head, **{k: v for k, v in summary.items() if k not in head}}


def details(summary: Summary) -> list[str]:
    lines = []
    for key, label in TEXT_DETAILS:
        value = summary.get(key)
        if isinstance(value, dict):
            value = (
                f"{value['name']} (namespace {value['namespace']}, key {value['key']}, "
                f"context {value.get('context') or '-'})"
            )
        if value:
            lines.append(f"{label}: {value}")
    return lines


def emit(value: Summary, output: str, render: Renderer | None = None) -> None:
    """One result on stdout: a document, a KIND/NAME line, or a short text result."""
    from ai_grid_e2e.rendering import DOCUMENT_FORMATS, dump

    if output in DOCUMENT_FORMATS:
        dump(value, output)
    elif output == "name":
        print(f"{value['kind']}/{value['name']}")
    elif value["result"] == "preview":
        print(f"{value['kind']}/{value['name']} (preview)")
        if render is not None:
            render(value, "text")
    else:
        print(f"{value['kind']}/{value['name']} {value['result']}")
        for line in details(value):
            print(line)


def missing_target(
    args: argparse.Namespace,
    summary: Summary,
    *,
    resource: str,
    name: str,
    render: Renderer | None = None,
) -> None:
    """A removal whose target is absent: NotFound (exit 1) unless ``--ignore-not-found``."""
    from ai_grid_e2e.errors import NotFoundError

    if not getattr(args, "ignore_not_found", False):
        raise NotFoundError(f'{resource} "{name}" not found.')
    event("not_found_ignored", resource=resource, target=name)
    if args.output not in ("text", "name"):
        emit(
            document(
                summary,
                resource=resource,
                name=name,
                result="not-found",
                changed=False,
                dry_run=bool(getattr(args, "dry_run", False)),
            ),
            args.output,
            render,
        )


def run_mutation(
    args: argparse.Namespace,
    summary: Summary,
    *,
    apply: Callable[[], Summary],
    replay_arguments: Callable[[bool], list[str]],
    render: Renderer,
    resource: str,
    name: str,
    result_name: Callable[[Summary], str] | None = None,
    existed: bool = False,
    confirmation: Confirmation | None = None,
    changed: bool = True,
    question: str = "Apply these changes?",
    reader: Callable[[str], str] | None = None,
    target: Summary | None = None,
    before_apply: Callable[[], None] | None = None,
) -> None:
    """kubectl-style output: stdout holds exactly one result; dry-run never prompts or writes.

    ``render`` prints the human preview. A preview shown before applying goes to
    stderr (interactive or ``-v``); the applied result is ``KIND/NAME RESULT``.
    Removing a missing target (nothing to change) is NotFound unless
    ``--ignore-not-found``. Destructive interactive consent is the exact-target
    prompt; ordinary changes use yes/no. A replay always omits consent.
    """
    from ai_grid_e2e.rendering import warn

    args = invocation(args)
    verbose = bool(getattr(args, "verbose", 0))
    event("mutation_plan", summary=summary)
    if args.verb in REMOVAL_VERBS and not changed:
        missing_target(args, summary, resource=resource, name=name, render=render)
        return
    requested = not args.dry_run and (args.apply or args.interactive and changed)
    preview = document(
        summary, resource=resource, name=name, result="preview", changed=changed, dry_run=True
    )
    warn(summary.get("warnings", []))
    if requested:
        if args.interactive or verbose:
            with redirect_stdout(sys.stderr):
                render(preview, "text")
    else:
        emit(preview, args.output, render)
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
        done = changed and result.get("status") not in UNCHANGED_STATUSES
        word = (
            "unchanged"
            if not done
            else "configured"
            if existed and args.verb in ("create", "deploy")
            else VERB_RESULTS[args.verb]
        )
        warn(w for w in result.get("warnings", []) if w not in summary.get("warnings", []))
        if verbose:
            with redirect_stdout(sys.stderr):
                render({**result, "kind": resource}, "text")
        emit(
            document(
                result,
                resource=resource,
                name=result_name(result) if result_name else name,
                result=word,
                changed=done,
                dry_run=False,
            ),
            args.output,
            render,
        )
    else:
        if requested and args.output != "text":
            emit(preview, args.output, render)
        if changed:
            print(not_applied_notice(args, confirmation, declined=requested), file=sys.stderr)
