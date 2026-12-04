"""Read tenant subscription inventory through the signed-in user's connection."""

import argparse
from collections.abc import Sequence
from typing import Any

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.cli_support import tenant_replay_arguments
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.rendering import Column, print_items
from ai_grid_e2e.tenant import subscription_view
from ai_grid_e2e.tenant_auth import (
    settings,
    tenant_arguments,
    user_connection,
)


def subscription_list_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("name", nargs="?", help="Optional exact administered subscription name")
    tenant_arguments(command)
    add_common_arguments(command, "output")


def model_limits(refs: Sequence[dict[str, Any]]) -> str:
    models = []
    for ref in refs:
        limits = ", ".join(
            f"{limit['limit']}/{limit['window']}" for limit in ref.get("token_rate_limits", [])
        )
        if ref.get("unlimited") is True:
            limits = "unlimited"
        models.append(f"{ref['name']}: {limits or 'not returned'}")
    return "; ".join(models)


SUBSCRIPTION_COLUMNS: tuple[Column, ...] = (
    ("SUBSCRIPTION", lambda item: subscription_view(item).name),
    ("ORGANIZATION", lambda item: subscription_view(item).organization_id),
    ("GROUPS", lambda item: list(subscription_view(item).groups)),
    ("MODELS / TOKEN LIMITS", lambda item: model_limits(subscription_view(item).model_refs)),
)


def print_subscriptions(
    subscriptions: list[dict[str, Any]], output: str, exact: str | None = None
) -> None:
    print_items(
        subscriptions,
        output,
        kind="subscription",
        columns=SUBSCRIPTION_COLUMNS,
        name=lambda item: subscription_view(item).name,
        exact=exact,
    )


def tenant_subscriptions_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    config = settings(args)
    with user_connection(config, interactive=args.interactive) as api:
        resolved = ["get", "subscriptions"] + ([args.name] if args.name else [])
        resolved += ["--tenant-url", api.origin] + tenant_replay_arguments(args)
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
        print_subscriptions(subscriptions, args.output, args.name)
