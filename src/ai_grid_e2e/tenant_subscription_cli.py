"""Read tenant subscription inventory through the signed-in user's connection."""

import argparse
import json
import sys
from typing import Any

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.rendering import table
from ai_grid_e2e.tenant import subscription_view
from ai_grid_e2e.tenant_auth import (
    browser_login_replay,
    settings,
    tenant_arguments,
    user_connection,
)


def subscription_list_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("name", nargs="?", help="Optional exact administered subscription name")
    tenant_arguments(command)
    add_common_arguments(command, "output")


def print_subscriptions(subscriptions: list[dict[str, Any]], output: str) -> None:
    if output == "json":
        print(json.dumps(subscriptions, indent=2))
        return
    if not subscriptions:
        print("No administered subscriptions available to the signed-in user.")
        return
    rows: list[tuple[str, ...]] = [
        ("SUBSCRIPTION", "ORGANIZATION", "GROUPS", "MODELS / TOKEN LIMITS")
    ]
    for item in sorted((subscription_view(sub) for sub in subscriptions), key=lambda sub: sub.name):
        models = []
        for ref in item.model_refs:
            limits = ", ".join(
                f"{limit['limit']}/{limit['window']}" for limit in ref["token_rate_limits"]
            )
            if ref.get("unlimited") is True:
                limits = "unlimited"
            models.append(f"{ref['name']}: {limits or 'not returned'}")
        rows.append(
            (
                item.name,
                item.organization_id or "-",
                ", ".join(item.groups) or "-",
                "; ".join(models) or "-",
            )
        )
    table(rows[1:], rows[0])


def tenant_subscriptions_command(args: argparse.Namespace) -> None:
    if args.interactive and not sys.stdin.isatty():
        raise AgError("Interactive sign-in requires a terminal; omit -i for automation.")
    config = settings(args)
    with user_connection(config, interactive=args.interactive) as api:
        resolved = ["get", "subscriptions"] + ([args.name] if args.name else [])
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
        subscriptions = api.subscriptions(args.name, administered=True)
        event(
            "tenant_subscriptions_listed",
            user_subject=api.identity["sub"],
            tenant_url=api.origin,
            count=len(subscriptions),
            tls_verification=not args.insecure,
        )
        print_subscriptions(subscriptions, args.output)
