"""Explicit provider/tenant selection for read-only catalog commands."""

import argparse
import json
from pathlib import Path
from typing import Any

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.provider import Provider
from ai_grid_e2e.provider_cli import provider_connection, resolve_provider_target
from ai_grid_e2e.rendering import table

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
    )


def validate_catalog_access(args: argparse.Namespace) -> None:
    incompatible = TENANT_OPTIONS if args.access == "provider" else PROVIDER_OPTIONS
    supplied = ["--" + name.replace("_", "-") for name in incompatible if getattr(args, name, None)]
    if args.access == "provider" and getattr(args, "login_timeout", 300) != 300:
        supplied.append("--login-timeout")
    if supplied:
        raise AgError(
            f"Options {', '.join(supplied)} do not apply to --as {args.access}; "
            "select the intended identity/API explicitly."
        )


def catalog_items(provider: Provider, service: str, name: str | None) -> list[dict[str, Any]]:
    if name is None:
        items = provider.items(service)
    elif service == "Tenants":
        items = [
            item
            for item in provider.items(service)
            if name in (item.get("id"), item.get("metadata", {}).get("name"))
        ]
        if len(items) != 1:
            raise AgError("Organization name/ID is missing or ambiguous in the provider catalog.")
    else:
        response = provider.call(service, "Get", {"id": name}, optional=True)
        if response is None:
            raise AgError("Resource is not available in the provider catalog.")
        item = response.get("object")
        if not isinstance(item, dict):
            raise AgError("Provider returned invalid catalog resource metadata.")
        items = [item]
    if any(
        not isinstance(item, dict)
        or not isinstance(item.get("id"), str)
        or not item["id"].strip()
        or not isinstance(item.get("spec", {}), dict)
        or not isinstance(item.get("status", {}), dict)
        for item in items
    ):
        raise AgError("Provider returned invalid catalog resource metadata.")
    if name is not None and service != "Tenants" and items[0]["id"] != name:
        raise AgError("Provider returned a different resource than requested.")
    return items


def print_catalog(items: list[dict[str, Any]], service: str, output: str) -> None:
    if output == "json":
        print(json.dumps(items, indent=2))
        return
    if not items:
        label = "organizations" if service == "Tenants" else service.lower()
        print(f"No {label} in the provider catalog.")
        return
    rows: list[tuple[str, ...]] = [
        ("MODEL", "PHASE", "ARTIFACT")
        if service == "Models"
        else ("ORGANIZATION", "ID", "DOMAINS", "IDENTITY PROVIDER")
        if service == "Tenants"
        else ("SUBSCRIPTION", "ORGANIZATION", "GROUPS", "MODELS / TOKEN LIMITS")
    ]
    for item in sorted(items, key=lambda item: item["id"]):
        spec = item.get("spec", {})
        if service == "Models":
            rows.append(
                (
                    item["id"],
                    str(item.get("status", {}).get("phase") or "unknown"),
                    str(spec.get("model", {}).get("uri") or "-"),
                )
            )
        elif service == "Tenants":
            rows.append(
                (
                    str(item.get("metadata", {}).get("name") or "-"),
                    item["id"],
                    ", ".join(spec.get("domains", [])) or "-",
                    str(spec.get("identityProvider", {}).get("title") or "-"),
                )
            )
        else:
            refs = []
            for ref in spec.get("modelRefs", []):
                limits = ", ".join(
                    f"{limit['limit']}/{limit['window']}"
                    for limit in ref.get("tokenRateLimits", [])
                )
                if ref.get("unlimited") is True:
                    limits = "unlimited"
                refs.append(f"{ref.get('modelId') or ref['name']}: {limits or 'not returned'}")
            rows.append(
                (
                    item["id"],
                    str(spec.get("organization", {}).get("id") or "-"),
                    ", ".join(spec.get("owner", {}).get("groups", [])) or "-",
                    "; ".join(refs) or "-",
                )
            )
    table(rows[1:], rows[0])


def provider_catalog_command(args: argparse.Namespace) -> None:
    resolve_provider_target(args)
    service = {
        "tenant-models": "Models",
        "tenant-subscriptions": "Subscriptions",
        "provider-organizations": "Tenants",
    }[args.kind]
    resource = "organizations" if service == "Tenants" else service.lower()
    with provider_connection(args) as provider:
        items = catalog_items(provider, service, args.name)
        exact = items[0]["id"] if service == "Tenants" and args.name is not None else args.name
        resolved = ["get", resource] + ([exact] if exact is not None else [])
        resolved += ["--as", "provider"]
        if args.environment.exists():
            resolved += ["--environment", str(args.environment.resolve())]
        for name in ("environment_context", *PROVIDER_OPTIONS):
            if name in ("context", "cluster", "kubeconfig"):
                continue
            value = getattr(args, name)
            if value is not None:
                resolved += ["--" + name.replace("_", "-"), str(value)]
        if args.original_kubeconfig:
            resolved += ["--kubeconfig", str(Path(args.original_kubeconfig).expanduser().resolve())]
        resolved += ["--output", args.output]
        event("execution", apply=False, **replay(resolved))
        # Render before recording success so malformed display metadata fails as an error.
        print_catalog(items, service, args.output)
        event(
            "provider_catalog_listed",
            provider_url=provider.base,
            resource=service,
            count=len(items),
            access="provider",
        )
