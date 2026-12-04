"""Provider reads and optimistic updates; never impersonates a tenant identity."""

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.catalog_cli import catalog_arguments
from ai_grid_e2e.cli_support import show_fields
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.mutations import Confirmation, run_mutation
from ai_grid_e2e.provider_cli import provider_connection, resolve_provider_target
from ai_grid_e2e.provider_resources import (
    check_model_placement as check_model_placement,
)
from ai_grid_e2e.provider_resources import (
    cluster_guard as cluster_guard,
)
from ai_grid_e2e.provider_resources import (
    cluster_items,
    patch_resource,
    plan_patch,
)
from ai_grid_e2e.provider_resources import (
    selector_matches as selector_matches,
)
from ai_grid_e2e.rendering import Column, print_items
from ai_grid_e2e.resource_kinds import by_name


def labels(item: dict[str, Any]) -> dict[str, Any]:
    return item.get("metadata", {}).get("labels", {}) or {}


CLUSTER_COLUMNS: tuple[Column, ...] = (
    ("NAME", lambda item: item["id"]),
    ("ROLE", lambda item: labels(item).get("ai-grid/role")),
    ("ENABLED", lambda item: labels(item).get("ai-grid/enabled")),
    ("AVAILABLE", lambda item: (item.get("status") or {}).get("available")),
)


def provider_arguments(command: argparse.ArgumentParser, *, named: bool = True) -> None:
    if named:
        command.add_argument("name", nargs="?")
    add_common_arguments(command, "environment", "environment_context", "interactive", "output")
    catalog_arguments(command, provider_only=True)


def patch_arguments(command: argparse.ArgumentParser, *, cluster: bool = False) -> None:
    provider_arguments(command)
    source = command.add_mutually_exclusive_group(required=True)
    action = source.add_argument("--patch", "-p", help="JSON merge patch; use a file for replay")
    action.audit_policy = "omit"  # type: ignore[attr-defined]
    source.add_argument("--patch-file", type=Path)
    command.add_argument("--type", choices=("merge",), default="merge")
    writes = command.add_mutually_exclusive_group()
    writes.add_argument("--apply", action="store_true")
    writes.add_argument("--dry-run", action="store_true")
    if cluster:
        command.add_argument(
            "--confirm-cluster", help="Exact cluster name for disruptive label updates"
        )


def provider_resource_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    resolve_provider_target(args)
    service = by_name(args.resource).service or ""
    with provider_connection(args) as provider:
        if args.kind == "provider-clusters":
            items = cluster_items(provider, args.name, cluster_type=args.cluster_type)
            print_items(
                items,
                args.output,
                kind="cluster",
                columns=CLUSTER_COLUMNS,
                name=lambda item: item["id"],
                exact=args.name,
            )
            event(
                "provider_catalog_listed",
                provider_url=provider.base,
                resource=service,
                count=len(items),
                access="provider",
                cluster_type=args.cluster_type,
            )
            return
        if not args.name:
            raise AgError("Patch requires an exact resource name or ID.")
        try:
            raw = args.patch_file.read_text() if args.patch_file else args.patch
            patch = json.loads(raw)
        except (OSError, ValueError):
            raise AgError("Cannot read a valid JSON patch.") from None
        plan = plan_patch(provider, service, args.name, patch)
        current, mask, disruptive = plan.current, plan.mask, plan.disruptive
        digest = hashlib.sha256(raw.encode()).hexdigest()
        summary = {
            "status": "preview",
            "id": current["id"],
            "fields": mask,
            "version": current["metadata"]["version"],
            "patch_sha256": digest,
        }
        if plan.warnings:
            summary["warnings"] = list(plan.warnings)

        confirmation = (
            Confirmation("cluster", current["id"], args.confirm_cluster) if disruptive else None
        )
        run_mutation(
            args,
            summary,
            apply=lambda: patch_resource(
                provider,
                service,
                current["id"],
                patch,
                expected_version=current["metadata"]["version"],
                confirmed_cluster=current["id"] if disruptive else None,
            ),
            replay_arguments=lambda execute: [
                "patch",
                args.resource,
                current["id"],
                *args.replay_flags("provider"),
                *(
                    ["--patch-file", str(args.patch_file)]
                    if args.patch_file
                    else ["--patch", args.patch]
                ),
                "--apply" if execute else "--dry-run",
            ],
            render=show_fields,
            resource=args.resource,
            name=current["id"],
            confirmation=confirmation,
            question="Apply this patch?",
            before_apply=lambda: event(
                "provider_patch",
                resource=service,
                target=current["id"],
                fields=mask,
                patch_sha256=digest,
                version=current["metadata"]["version"],
            ),
        )
