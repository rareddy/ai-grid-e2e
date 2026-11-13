"""Read-only usage summaries/log metadata through the cloud provider console."""

import argparse
import json
from pathlib import Path

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.command_context import command_context, invocation
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.provider_cli import provider_connection, resolve_provider_target
from ai_grid_e2e.resource_cli import provider_arguments
from ai_grid_e2e.usage import GROUPS, Usage, Window, selector


def usage_arguments(command: argparse.ArgumentParser) -> None:
    provider_arguments(command, named=False)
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
    resolved_args = resolve_provider_target(args)
    environment = resolved_args.state.environment
    configured = environment.provider.get("usage_datasource") if environment else None
    with provider_connection(args) as provider:
        usage = Usage.discover(provider, args.datasource or configured)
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
        if args.output == "json":
            print(json.dumps(result, indent=2))
        else:
            print(f"Usage ({view}): {window.start.isoformat()} to {window.end.isoformat()}")
            if not rows:
                print(
                    "No usage records returned; check the window, traffic, capture and ingestion."
                )
            for row in rows:
                print(json.dumps(row, ensure_ascii=True))
            if truncated:
                print(
                    "More usage logs exist; narrow the window or increase --limit (maximum 1000)."
                )
