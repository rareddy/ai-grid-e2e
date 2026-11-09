"""Login, inspect and close named local browser sessions."""

import argparse
import json
from typing import Any

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.browser_sessions import session_inventory
from ai_grid_e2e.cli_support import tenant_replay_arguments
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError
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
            config, stop=stopping, all_sessions=(not args.session if not stopping else args.all)
        )
        event(
            "browser_sessions_closed" if stopping else "browser_sessions_listed",
            count=len(result),
            sessions=[item["session"] for item in result],
        )
    if args.output == "json":
        print(json.dumps(result, indent=2))
    elif isinstance(result, list):
        if not result:
            print("No matching browser sessions.")
        for item in result:
            print(
                f"{item['session']}  {item['state']}  subject={item.get('subject') or '-'}  "
                f"TLS={'verified' if item['tls_verification'] else 'insecure'}  "
                f"age={item.get('age_seconds', '-')}s idle={item.get('idle_seconds', '-')}s"
            )
    else:
        print(f"Session {result['session']}: {result['state']} (subject={result['subject']})")
