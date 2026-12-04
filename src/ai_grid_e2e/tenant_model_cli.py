"""Read-only model discovery as the authenticated tenant admin or tenant user."""

import argparse
from typing import Any

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.cli_support import tenant_replay_arguments
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.rendering import Column, print_items
from ai_grid_e2e.tenant_auth import (
    settings,
    tenant_arguments,
    user_connection,
)


def model_list_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("name", nargs="?", help="Optional exact model ID from the available list")
    tenant_arguments(command)
    add_common_arguments(command, "output")


def ready(model: dict[str, Any]) -> str:
    value = model.get("ready")
    return "yes" if value is True else "no" if value is False else "unknown"


def subscription_names(model: dict[str, Any]) -> list[str]:
    return [
        str(item["name"])
        for item in model.get("subscriptions") or []
        if isinstance(item, dict) and item.get("name")
    ]


MODEL_COLUMNS: tuple[Column, ...] = (
    ("MODEL", lambda model: model["id"]),
    ("READY", ready),
    ("SUBSCRIPTIONS", subscription_names),
    ("ENDPOINT", lambda model: model.get("url")),
)


def print_models(models: list[dict[str, Any]], output: str, exact: str | None = None) -> None:
    print_items(
        models,
        output,
        kind="model",
        columns=MODEL_COLUMNS,
        name=lambda model: model["id"],
        exact=exact,
    )


def tenant_models_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    config = settings(args)
    with user_connection(config, interactive=args.interactive) as api:
        resolved = ["get", "models"] + ([args.name] if args.name else [])
        resolved += ["--tenant-url", api.origin] + tenant_replay_arguments(args)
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
        print_models(models, args.output, args.name)
