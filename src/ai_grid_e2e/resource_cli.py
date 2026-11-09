"""Provider reads and optimistic updates; never impersonates a tenant identity."""

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.catalog_cli import catalog_arguments, catalog_items
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError, ContractError
from ai_grid_e2e.mutations import Confirmation, run_mutation
from ai_grid_e2e.provider_cli import provider_connection, resolve_provider_target
from ai_grid_e2e.provider_resources import (
    check_model_placement as check_model_placement,
)
from ai_grid_e2e.provider_resources import (
    cluster_guard as cluster_guard,
)
from ai_grid_e2e.provider_resources import (
    patch_resource,
    plan_patch,
)
from ai_grid_e2e.provider_resources import (
    selector_matches as selector_matches,
)
from ai_grid_e2e.rendering import render

SERVICES = {
    "model": "Models",
    "subscription": "Subscriptions",
    "organization": "Tenants",
    "cluster": "Clusters",
}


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
    service = SERVICES[args.resource]
    with provider_connection(args) as provider:
        if args.kind == "provider-members":
            if not args.name:
                raise AgError("Provide an organization name or ID.")
            org = catalog_items(provider, "Tenants", args.name)[0]
            items = []
            expected_total: int | None = None
            for offset in range(0, 100000, 100):
                page = provider.call(
                    "Tenants", "ListMembers", {"id": org["id"], "offset": offset, "limit": 100}
                )
                if page is None:
                    raise ContractError("Provider returned no member inventory.")
                batch = page.get("items", [])
                total = page.get("total")
                if (
                    not isinstance(batch, list)
                    or len(batch) > 100
                    or any(not isinstance(item, dict) or not item.get("id") for item in batch)
                    or page.get("size", len(batch)) != len(batch)
                    or (total is not None and (type(total) is not int or total < 0))
                ):
                    raise AgError("Invalid member inventory.")
                if total is not None:
                    if expected_total is not None and total != expected_total:
                        raise AgError("Member inventory changed during listing; retry.")
                    expected_total = total
                items.extend(batch)
                if len(items) == expected_total:
                    break
                if len(batch) < 100:
                    if expected_total is not None and len(items) != expected_total:
                        raise AgError("Member inventory is incomplete.")
                    break
            else:
                raise AgError("Member pagination exceeded its bound.")
            # Member representations are explicitly selected; never dump arbitrary auth data.
            items = [
                {
                    k: v
                    for k, v in item.items()
                    if k in ("id", "username", "email", "firstName", "lastName", "enabled")
                }
                for item in items
            ]
            render(items, args.output)
            return
        if args.kind == "provider-clusters":
            render(catalog_items(provider, service, args.name), args.output)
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

        def emit(value: dict[str, Any], output: str) -> None:
            render(value, output)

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
            render=emit,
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
