"""Read-only usage summaries/log metadata: provider (CPA relay) or tenant (portal)."""

import argparse
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.catalog_cli import validate_catalog_access
from ai_grid_e2e.cli_support import tenant_replay_arguments
from ai_grid_e2e.command_context import command_context, invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError, ValidationError
from ai_grid_e2e.provider_cli import provider_connection, resolve_provider_target
from ai_grid_e2e.rendering import DOCUMENT_FORMATS, Column, cell, dump, notice, table, warn
from ai_grid_e2e.tenant_auth import settings, tenant_arguments, user_connection
from ai_grid_e2e.usage import GROUPS, TENANT_SCOPES, Usage, Window, selector


def usage_arguments(command: argparse.ArgumentParser) -> None:
    tenant_arguments(command)
    add_common_arguments(command, "output")
    command.add_argument(
        "--as",
        dest="access",
        choices=("provider", "tenant"),
        default="provider",
        help="Identity/API scope (default: provider, CPA relay); tenant reads through the "
        "portal as the signed-in user, limited to their organization",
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
    command.add_argument(
        "--scope",
        choices=TENANT_SCOPES,
        help="Tenant only: own (default) is the signed-in user's usage; organization is "
        "the whole organization, for organization admins",
    )
    command.set_defaults(kind="provider-usage")
    command.add_argument(
        "--summary",
        action="store_true",
        help="Aggregate request/token metrics (default); cannot combine with --limit",
    )
    dates = command.add_mutually_exclusive_group()
    dates.add_argument(
        "--since", help="Lookback duration, e.g. 30m, 1h, 1d; default 1h, maximum 7d"
    )
    dates.add_argument(
        "--start", help="Start RFC3339 timestamp with timezone, whole-second precision"
    )
    command.add_argument("--end", help="End RFC3339 timestamp; defaults to the current UTC second")
    command.add_argument(
        "--datasource",
        help="Exposed Loki datasource name; default provider.usage-datasource, "
        "else the only one exposed",
    )
    for flag in GROUPS:
        option = (
            "--organization-id"
            if flag == "organization"
            else "--user-id"
            if flag == "user"
            else "--usage-cluster"
            if flag == "cluster"
            else "--" + flag
        )
        command.add_argument(
            option, dest="filter_" + flag, help=f"Exact {flag} value in usage records"
        )
    command.add_argument(
        "--group-by",
        action="append",
        choices=tuple(GROUPS),
        help="Summary grouping; repeat as needed, default model",
    )
    command.add_argument(
        "--limit",
        type=int,
        help="List this many individual log records instead of a summary (1–1000)",
    )


def usage_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    window = Window.resolve(args.since, args.start, args.end)
    filters = {
        field: getattr(args, "filter_" + name)
        for name, field in GROUPS.items()
        if getattr(args, "filter_" + name) is not None
    }
    selector(filters)  # Validate before connecting/authenticating.
    if args.output == "name":
        raise ValidationError("Usage has no resource names; use -o json, -o yaml or text.")
    if args.summary and args.limit is not None:
        raise AgError(
            "--limit applies only to usage-log records; summaries use full-window queries."
        )
    args = args.with_options(summary=args.limit is None)
    view = "summary" if args.summary else "logs"
    if not args.summary and args.group_by is not None:
        raise AgError("--group-by applies to summaries; omit --limit.")
    limit = args.limit if args.limit is not None else 100
    if not 1 <= limit <= 1000:
        raise AgError("Usage log --limit must be between 1 and 1000.")
    groups = args.group_by or ["model"]
    if len(set(groups)) != len(groups):
        raise AgError("Select distinct usage grouping fields.")
    validate_catalog_access(args)
    if args.access == "tenant":
        if args.datasource:
            raise AgError("--datasource applies to --as provider; tenants use --scope.")
        tenant_usage(args, window, filters, groups, limit, view)
        return
    if args.scope:
        raise AgError("--scope applies to --as tenant.")
    environment = resolve_provider_target(args).state.environment
    with provider_connection(args) as provider:
        usage = Usage.discover(provider, args.datasource, environment=environment)
        resolved = [
            "get",
            "usage",
            "--start",
            window.start.isoformat(),
            "--end",
            window.end.isoformat(),
            "--datasource",
            usage.datasource,
        ]
        if args.environment.exists():
            resolved += ["--environment", str(args.environment.resolve())]
        for name in (
            "environment_context",
            "provider_context",
            "provider_url",
            "provider_namespace",
            "provider_route",
            "provider_ca_file",
            "provider_token_env",
            "provider_identity",
        ):
            value = getattr(args, name)
            if value is not None:
                resolved += ["--" + name.replace("_", "-"), str(value)]
        if original_kubeconfig := command_context(args).original_kubeconfig:
            resolved += [
                "--kubeconfig",
                str(Path(original_kubeconfig).expanduser().resolve()),
            ]
        for name in GROUPS:
            value = getattr(args, "filter_" + name)
            if value is not None:
                flag = (
                    "organization-id"
                    if name == "organization"
                    else "user-id"
                    if name == "user"
                    else "usage-cluster"
                    if name == "cluster"
                    else name
                )
                resolved += ["--" + flag, value]
        if not args.summary:
            rows, truncated = usage.logs(window, filters, limit)
            resolved += ["--limit", str(limit)]
        else:
            rows, truncated = usage.summary(window, filters, groups), False
            resolved += ["--summary"]
            for group in groups:
                resolved += ["--group-by", group]
        resolved += ["--output", args.output]
        event("execution", apply=False, **replay(resolved))
        result = {
            "access": "provider",
            "view": view,
            "project": usage.project,
            "datasource": usage.datasource,
            **window.describe(),
            "filters": filters,
            "group_by": groups if args.summary else [],
            "truncated": truncated,
            "rows": rows,
        }
        event("provider_usage_fetched", view=view, count=len(rows), truncated=truncated)
        print_usage(result, args.output)


def timestamp(row: dict[str, Any]) -> str:
    moment = datetime.fromtimestamp(int(row["timestamp_ns"]) / 1e9, tz=UTC)
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


RECORD_COLUMNS: tuple[Column, ...] = (
    ("TIME", timestamp),
    ("MODEL", lambda row: row.get("model")),
    ("USER", lambda row: row.get("user_id")),
    ("KEY", lambda row: row.get("key_name")),
    ("SUBSCRIPTION", lambda row: row.get("subscription")),
    ("CLUSTER", lambda row: row.get("cluster_name")),
    ("TYPE", lambda row: row.get("response_type")),
    ("CODE", lambda row: row.get("response_code")),
    ("TOKENS", lambda row: row.get("tokens_total")),
)
TOKEN_COLUMNS: tuple[Column, ...] = (
    ("REQUESTS", lambda row: row.get("requests")),
    ("TOKENS", lambda row: row.get("tokens_total")),
    ("PROMPT", lambda row: row.get("tokens_prompt")),
    ("COMPLETION", lambda row: row.get("tokens_completion")),
)


def summary_columns(groups: list[str]) -> tuple[Column, ...]:
    labels = [(group.upper(), GROUPS[group]) for group in groups]
    labels.append(("TYPE", "response_type"))
    return (
        *((header, lambda row, key=key: row.get(key)) for header, key in labels),
        *TOKEN_COLUMNS,
    )


def print_usage(result: dict[str, Any], output: str) -> None:
    """A usage report is one object (metadata and rows); text shows the rows as a table."""
    if output == "name":
        raise ValidationError("Usage has no resource names; use -o json, -o yaml or text.")
    if output in DOCUMENT_FORMATS:
        dump(result, output)
        return
    notice(f"Usage ({result['view']}): {result['start']} to {result['end']}")
    columns = summary_columns(result["group_by"]) if result["view"] == "summary" else RECORD_COLUMNS
    table(
        [[cell(read(row)) for _, read in columns] for row in result["rows"]],
        [h for h, _ in columns],
    )
    if result["truncated"]:
        warn(["More usage logs exist; narrow the window or increase --limit (maximum 1000)."])


def filter_flags(args: argparse.Namespace) -> list[str]:
    resolved: list[str] = []
    for name in GROUPS:
        value = getattr(args, "filter_" + name)
        if value is not None:
            flag = {"organization": "organization-id", "user": "user-id"}.get(
                name, "usage-cluster" if name == "cluster" else name
            )
            resolved += ["--" + flag, value]
    return resolved


def tenant_usage(
    args: argparse.Namespace,
    window: Window,
    filters: dict[str, str],
    groups: list[str],
    limit: int,
    view: str,
) -> None:
    """Usage as the signed-in tenant user, through the portal's Perses proxy."""
    args = invocation(args)
    scope = args.scope or "own"
    config = settings(args)
    with user_connection(config, interactive=args.interactive) as api:
        usage = Usage.discover_tenant(api, scope)
        resolved = ["get", "usage", "--as", "tenant", "--scope", scope]
        resolved += ["--start", window.start.isoformat(), "--end", window.end.isoformat()]
        resolved += ["--tenant-url", api.origin] + tenant_replay_arguments(args)
        resolved += filter_flags(args)
        if args.summary:
            rows, truncated = usage.summary(window, filters, groups), False
            resolved += ["--summary"] + [x for g in groups for x in ("--group-by", g)]
        else:
            rows, truncated = usage.logs(window, filters, limit)
            resolved += ["--limit", str(limit)]
        resolved += ["--output", args.output]
        event("execution", apply=False, **replay(resolved))
        result = {
            "access": "tenant",
            "scope": scope,
            "view": view,
            "user_subject": api.identity.get("sub"),
            "project": usage.project,
            "datasource": usage.datasource,
            **window.describe(),
            "filters": filters,
            "group_by": groups if args.summary else [],
            "truncated": truncated,
            "rows": rows,
        }
        event("tenant_usage_fetched", view=view, scope=scope, count=len(rows), truncated=truncated)
        print_usage(result, args.output)
