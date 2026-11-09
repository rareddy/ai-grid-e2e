"""Login, inspect and close named local browser sessions."""

import argparse
import json
import sys
from typing import Any

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.browser_sessions import session_inventory
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.tenant_auth import (
    browser_login_replay,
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
    if getattr(args, "all", False) and args.session:
        raise AgError("Select --all or --session, not both.")
    if args.ephemeral:
        raise AgError("Session management requires persistent sessions; omit --ephemeral.")
    if args.interactive and not sys.stdin.isatty():
        raise AgError("Interactive login requires a terminal.")
    config = settings(args)
    resolved = [args.verb]
    if args.verb in ("get", "list"):
        resolved += ["sessions"]
    resolved += ["--tenant-url", config["url"], "--environment", str(args.environment)]
    if args.environment_context:
        resolved += ["--environment-context", args.environment_context]
    if args.session:
        resolved += ["--session", args.session]
    if args.insecure:
        resolved += ["--insecure"]
    if config.get("ca_file"):
        resolved += ["--tenant-ca-file", config["ca_file"]]
    resolved += ["--login-timeout", str(config["login_timeout"])]
    if args.verb == "login":
        resolved += browser_login_replay(args)
    if args.verb == "login" and args.interactive:
        resolved += ["--interactive"]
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
