"""Login, inspect and close named local browser sessions."""

import argparse
from typing import Any

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.browser_sessions import session_inventory
from ai_grid_e2e.cli_support import tenant_replay_arguments
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.rendering import (
    DOCUMENT_FORMATS,
    NO_RESOURCES,
    Column,
    cell,
    dump,
    notice,
    table,
)
from ai_grid_e2e.tenant_auth import (
    settings,
    tenant_arguments,
    user_connection,
)


def session_arguments(command: argparse.ArgumentParser, *, logout: bool = False) -> None:
    tenant_arguments(command)
    add_common_arguments(command, "output")
    if logout:
        command.add_argument(
            "--all", action="store_true", help="Close all sessions in this environment"
        )
    command.set_defaults(kind="browser-session")


def session_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    if getattr(args, "all", False) and args.session:
        raise AgError("Select --all or --session, not both.")
    if args.ephemeral:
        raise AgError("Session management requires persistent sessions; omit --ephemeral.")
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
        if args.user_token_env:
            raise AgError("ag login opens a browser session; omit --user-token-env.")
        config.pop("user_token_env", None)
        with user_connection(config, interactive=args.interactive) as api:
            result: Any = {
                "session": config["session"],
                "subject": api.identity["sub"],
                "state": "authenticated",
            }
    else:
        stopping = args.verb == "logout"
        result = session_inventory(
            config, stop=stopping, all_sessions=(not named if not stopping else args.all)
        )
        event(
            "browser_sessions_closed" if stopping else "browser_sessions_listed",
            count=len(result),
            sessions=[item["session"] for item in result],
        )
    items = result if isinstance(result, list) else [result]
    if args.output in DOCUMENT_FORMATS:
        dump(result, args.output)
    elif args.output == "name":
        for item in items:
            print(f"session/{item['session']}")
    elif args.verb == "login":
        print(f"session/{result['session']} signed in (subject {result['subject']})")
    elif args.verb == "logout":
        if not items:
            notice(NO_RESOURCES)
        for item in items:
            print(f"session/{item['session']} {item['state']}")
    else:
        table(
            [[cell(read(item)) for _, read in SESSION_COLUMNS] for item in items],
            [header for header, _ in SESSION_COLUMNS],
        )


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
