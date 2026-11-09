"""Read-only model discovery as the authenticated tenant admin or tenant user."""

import argparse
import json
import sys
from typing import Any

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.rendering import table
from ai_grid_e2e.tenant_auth import (
    browser_login_replay,
    settings,
    tenant_arguments,
    user_connection,
)


def model_list_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("name", nargs="?", help="Optional exact model ID from the available list")
    tenant_arguments(command)
    add_common_arguments(command, "output")


def print_models(models: list[dict[str, Any]], output: str) -> None:
    if output == "json":
        print(json.dumps({"object": "list", "data": models}, indent=2))
        return
    if not models:
        print("No models available to the signed-in user.")
        return
    rows: list[tuple[str, ...]] = [("MODEL", "READY", "SUBSCRIPTIONS", "ENDPOINT")]
    for model in sorted(models, key=lambda item: item["id"]):
        ready = model.get("ready")
        subscriptions = model.get("subscriptions") or []
        rows.append(
            (
                model["id"],
                "yes" if ready is True else "no" if ready is False else "unknown",
                ", ".join(
                    str(item["name"])
                    for item in subscriptions
                    if isinstance(item, dict) and item.get("name")
                )
                or "-",
                str(model.get("url") or "-"),
            )
        )
    table(rows[1:], rows[0])


def tenant_models_command(args: argparse.Namespace) -> None:
    if args.interactive and not sys.stdin.isatty():
        raise AgError("Interactive sign-in requires a terminal; use --user-token-env for CI.")
    config = settings(args)
    with user_connection(config, interactive=args.interactive) as api:
        resolved = ["get", "models"] + ([args.name] if args.name else [])
        resolved += ["--tenant-url", api.origin, "--environment", str(args.environment)]
        for flag in (
            "environment_context",
            "tenant_ca_file",
            "user_token_env",
            "login_timeout",
            "session",
        ):
            value = getattr(args, flag)
            if value:
                resolved += ["--" + flag.replace("_", "-"), str(value)]
        if args.interactive:
            resolved += ["--interactive"]
        resolved += browser_login_replay(args)
        if args.insecure:
            resolved += ["--insecure"]
        if args.ephemeral:
            resolved += ["--ephemeral"]
        resolved += ["--output", args.output]
        event("execution", apply=False, **replay(resolved))
        models = api.models(args.name)
        event(
            "tenant_models_listed",
            user_subject=api.identity["sub"],
            tenant_url=api.origin,
            count=len(models),
            tls_verification=not args.insecure,
        )
        print_models(models, args.output)
