"""Login, inspect and close named local browser sessions."""

import argparse
from typing import Any

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.browser_sessions import replace_changed_session, session_inventory
from ai_grid_e2e.cli_support import tenant_replay_arguments
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.mutations import document, emit, missing_target
from ai_grid_e2e.rendering import (
    DOCUMENT_FORMATS,
    NO_RESOURCES,
    Column,
    dump,
    notice,
    print_items,
)
from ai_grid_e2e.tenant_auth import (
    settings,
    tenant_arguments,
    user_connection,
)
from ai_grid_e2e.tenant_target import TenantTarget

KIND = "session"


def session_arguments(
    command: argparse.ArgumentParser, *, login: bool = False, logout: bool = False
) -> None:
    tenant_arguments(command, login=login)
    add_common_arguments(command, "output")
    if logout:
        add_common_arguments(command, "ignore_not_found")
        command.add_argument(
            "--all", action="store_true", help="Close all sessions in this environment"
        )
    command.set_defaults(kind=KIND)


def session_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    if getattr(args, "all", False) and args.session:
        raise AgError("Select --all or --session, not both.")
    # settings() fills in the default session name; listing every session depends on
    # whether --session was given, so read it first.
    named = bool(args.session)
    config = settings(args)
    resolved = [args.verb]
    if args.verb in ("get", "list"):
        resolved += ["sessions"]
    resolved += ["--tenant-url", config["url"]] + tenant_replay_arguments(args)
    if getattr(args, "all", False):
        resolved += ["--all"]
    resolved += ["--output", args.output]
    event("execution", apply=False, **replay(resolved))
    if args.verb == "login":
        login(args, config)
    elif args.verb == "logout":
        logout(args, config)
    else:
        items = session_inventory(config, all_sessions=not named)
        event(
            "browser_sessions_listed",
            count=len(items),
            sessions=[item["session"] for item in items],
        )
        print_items(items, args.output, kind=KIND, columns=SESSION_COLUMNS, name=session_name)


def login(args: argparse.Namespace, config: TenantTarget) -> None:
    """Sign in, or reuse an already signed-in session; there is no preview step."""
    if args.user_token_env:
        raise AgError("ag login opens a browser session; omit --user-token-env.")
    config.pop("user_token_env", None)
    if replace_changed_session(config) and args.verbose:
        notice(
            f"Logged out session {config['session']}: its TLS or network settings differ "
            "from this login."
        )
    signed_in = any(item["state"] == "authenticated" for item in session_inventory(config))
    with user_connection(config, interactive=args.interactive, sign_in=True) as api:
        subject = api.identity["sub"]
    emit(
        document(
            {"subject": subject},
            resource=KIND,
            name=config["session"],
            result="unchanged" if signed_in else "signed-in",
            changed=not signed_in,
            dry_run=False,
        ),
        args.output,
    )


def logout(args: argparse.Namespace, config: TenantTarget) -> None:
    """Close the selected session (or ``--all``); a missing session is NotFound."""
    items = session_inventory(config, stop=True, all_sessions=args.all)
    event(
        "browser_sessions_closed",
        count=len(items),
        sessions=[item["session"] for item in items],
    )
    if not items:
        if args.all:
            notice(NO_RESOURCES)
        else:
            missing_target(args, {}, resource=KIND, name=config["session"])
        return
    results = [
        document(
            {"subject": item.get("subject")},
            resource=KIND,
            name=session_name(item),
            result="logged-out" if item.get("stopped") else "unchanged",
            changed=bool(item.get("stopped")),
            dry_run=False,
        )
        for item in items
    ]
    if args.output in DOCUMENT_FORMATS:
        dump(results if args.all else results[0], args.output)
    else:
        for result in results:
            emit(result, args.output)


def session_name(item: dict[str, Any]) -> str:
    return str(item["session"])


def seconds(value: object) -> str:
    return "-" if value is None else f"{value}s"


SESSION_COLUMNS: tuple[Column, ...] = (
    ("SESSION", lambda item: item["session"]),
    ("STATE", lambda item: item["state"]),
    ("SUBJECT", lambda item: item.get("subject")),
    ("TLS", lambda item: "verified" if item.get("tls_verification") else "insecure"),
    ("AGE", lambda item: seconds(item.get("age_seconds"))),
    ("IDLE", lambda item: seconds(item.get("idle_seconds"))),
)
