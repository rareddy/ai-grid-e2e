"""Explicit provider/tenant selection for read-only catalog commands."""

import argparse
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.command_context import command_context, invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.provider_cli import provider_connection, resolve_provider_target
from ai_grid_e2e.provider_resources import catalog_items as catalog_items
from ai_grid_e2e.rendering import Column, print_items
from ai_grid_e2e.resource_kinds import by_name

PROVIDER_OPTIONS = (
    "context",
    "cluster",
    "kubeconfig",
    "provider_context",
    "provider_url",
    "provider_namespace",
    "provider_route",
    "provider_ca_file",
    "provider_token_env",
    "provider_identity",
)
TENANT_OPTIONS = (
    "tenant_url",
    "tenant_ca_file",
    "session",
    "username",
    "password_env",
    "login_origin",
    "login_idp",
    "browser",
    "headed",
    "ephemeral",
    "insecure",
    "user_token_env",
    "discovery_context",
)


def catalog_arguments(command: argparse.ArgumentParser, *, provider_only: bool = False) -> None:
    command.add_argument(
        "--as",
        dest="access",
        choices=("provider",) if provider_only else ("tenant", "provider"),
        default="provider" if provider_only else "tenant",
        help="Provider API and platform credentials"
        if provider_only
        else "Identity/API scope (default: tenant); provider uses platform credentials",
    )
    add_common_arguments(
        command,
        "context",
        "cluster",
        "kubeconfig",
        "provider_context",
        "provider_url",
        "provider_namespace",
        "provider_route",
        "provider_ca_file",
        "provider_token_env",
        "provider_identity",
    )


def validate_catalog_access(args: argparse.Namespace) -> None:
    args = invocation(args)
    incompatible = TENANT_OPTIONS if args.access == "provider" else PROVIDER_OPTIONS
    supplied = ["--" + name.replace("_", "-") for name in incompatible if getattr(args, name, None)]
    if args.access == "provider" and getattr(args, "login_timeout", 300) != 300:
        supplied.append("--login-timeout")
    if supplied:
        raise AgError(
            f"Options {', '.join(supplied)} do not apply to --as {args.access}; "
            "select the intended identity/API explicitly."
        )


def enum_label(value: object, prefix: str) -> str:
    """Short protobuf enum label, e.g. MODEL_MAAS_STATE_AVAILABLE -> AVAILABLE."""
    text = str(value or "")
    text = text.removeprefix(prefix)
    return text if text and text != "UNSPECIFIED" else "-"


def token_limits(item: dict[str, Any]) -> str:
    refs = []
    for ref in item.get("spec", {}).get("modelRefs", []):
        limits = ", ".join(
            f"{limit['limit']}/{limit['window']}" for limit in ref.get("tokenRateLimits", [])
        )
        if ref.get("unlimited") is True:
            limits = "unlimited"
        refs.append(f"{ref.get('modelId') or ref['name']}: {limits or 'not returned'}")
    return "; ".join(refs)


def status(item: dict[str, Any]) -> dict[str, Any]:
    return item.get("status", {}) or {}


CATALOG_VIEWS: dict[str, tuple[str, tuple[Column, ...], Callable[[dict[str, Any]], object]]] = {
    "Models": (
        "model",
        (
            ("MODEL", lambda item: item["id"]),
            ("PHASE", lambda item: status(item).get("phase") or "unknown"),
            ("STATE", lambda item: enum_label(status(item).get("state"), "MODEL_STATE_")),
            ("MAAS", lambda item: enum_label(status(item).get("maas"), "MODEL_MAAS_STATE_")),
            ("ARTIFACT", lambda item: item.get("spec", {}).get("model", {}).get("uri")),
            (
                "MESSAGE",
                lambda item: status(item).get("maasMessage") or status(item).get("message"),
            ),
        ),
        lambda item: item["id"],
    ),
    "Tenants": (
        "organization",
        (
            ("ORGANIZATION", lambda item: item.get("metadata", {}).get("name")),
            ("ID", lambda item: item["id"]),
            ("DOMAINS", lambda item: item.get("spec", {}).get("domains", [])),
            (
                "IDENTITY PROVIDER",
                lambda item: item.get("spec", {}).get("identityProvider", {}).get("title"),
            ),
        ),
        lambda item: item.get("metadata", {}).get("name") or item["id"],
    ),
    "Subscriptions": (
        "subscription",
        (
            ("SUBSCRIPTION", lambda item: item["id"]),
            ("ORGANIZATION", lambda item: item.get("spec", {}).get("organization", {}).get("id")),
            ("GROUPS", lambda item: item.get("spec", {}).get("owner", {}).get("groups", [])),
            ("MODELS / TOKEN LIMITS", token_limits),
        ),
        lambda item: item["id"],
    ),
}


def print_catalog(
    items: list[dict[str, Any]], service: str, output: str, exact: str | None = None
) -> None:
    kind, columns, name = CATALOG_VIEWS[service]
    print_items(
        items,
        output,
        kind=kind,
        columns=columns,
        name=name,
        exact=exact,
    )


def provider_catalog_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    resolve_provider_target(args)
    kind = by_name(args.resource)
    service = kind.service or ""
    with provider_connection(args) as provider:
        items = catalog_items(provider, service, args.name)
        exact = items[0]["id"] if kind.named_lookup and args.name is not None else args.name
        resolved = ["get", kind.plural] + ([exact] if exact is not None else [])
        resolved += ["--as", "provider"]
        if args.environment.exists():
            resolved += ["--environment", str(args.environment.resolve())]
        for name in ("environment_context", *PROVIDER_OPTIONS):
            if name in ("context", "cluster", "kubeconfig"):
                continue
            value = getattr(args, name)
            if value is not None:
                resolved += ["--" + name.replace("_", "-"), str(value)]
        if original_kubeconfig := command_context(args).original_kubeconfig:
            resolved += [
                "--kubeconfig",
                str(Path(original_kubeconfig).expanduser().resolve()),
            ]
        resolved += ["--output", args.output]
        event("execution", apply=False, **replay(resolved))
        # Render before recording success so malformed display metadata fails as an error.
        print_catalog(items, service, args.output, args.name)
        event(
            "provider_catalog_listed",
            provider_url=provider.base,
            resource=service,
            count=len(items),
            access="provider",
        )
