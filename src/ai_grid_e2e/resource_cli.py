"""Provider reads and optimistic updates; never impersonates a tenant identity."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.catalog_cli import catalog_arguments, catalog_items
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError, ContractError
from ai_grid_e2e.models import placement_clusters
from ai_grid_e2e.patching import prepare
from ai_grid_e2e.policy import is_protected
from ai_grid_e2e.provider_cli import provider_connection, resolve_provider_target
from ai_grid_e2e.rendering import render

SERVICES = {
    "model": "Models",
    "subscription": "Subscriptions",
    "organization": "Tenants",
    "cluster": "Clusters",
}


def check_model_placement(provider: Any, updated: dict[str, Any]) -> None:
    placement = updated.get("spec", {}).get("placement", {})
    expressions = placement.get("labelSelector", {}).get("matchExpressions", [])
    targets: set[str] = set()
    for expression in expressions:
        if expression.get("key") == "name" and expression.get("operator") == "In":
            names = expression.get("values", [])
            if not isinstance(names, list) or any(not isinstance(n, str) for n in names):
                raise AgError("Placement requires exact cluster names.")
            targets.update(names)
    if not targets:
        raise AgError("Placement must include a nonempty name In cluster selector.")
    if targets - set(placement_clusters(provider)):
        raise AgError("Placement includes clusters that are not eligible inference targets.")


def provider_arguments(command: argparse.ArgumentParser, *, named: bool = True) -> None:
    if named:
        command.add_argument("name", nargs="?")
    add_common_arguments(command, "environment", "environment_context", "interactive", "output")
    catalog_arguments(command, provider_only=True)


def patch_arguments(command: argparse.ArgumentParser, *, cluster: bool = False) -> None:
    provider_arguments(command)
    source = command.add_mutually_exclusive_group(required=True)
    source.add_argument("--patch", "-p", help="JSON merge patch; use a file for replay")
    source.add_argument("--patch-file", type=Path)
    command.add_argument("--type", choices=("merge",), default="merge")
    writes = command.add_mutually_exclusive_group()
    writes.add_argument("--apply", action="store_true")
    writes.add_argument("--dry-run", action="store_true")
    if cluster:
        command.add_argument(
            "--confirm-cluster", help="Exact cluster name for disruptive label updates"
        )


def selector_matches(labels: dict[str, Any], selector: dict[str, Any]) -> bool:
    if any(labels.get(k) != v for k, v in selector.get("matchLabels", {}).items()):
        return False
    for expression in selector.get("matchExpressions", []):
        key, operation, values = (
            expression.get("key"),
            expression.get("operator"),
            expression.get("values", []),
        )
        if operation == "In" and labels.get(key) not in values:
            return False
        if operation == "NotIn" and labels.get(key) in values:
            return False
        if operation == "Exists" and key not in labels:
            return False
        if operation == "DoesNotExist" and key in labels:
            return False
        if operation not in ("In", "NotIn", "Exists", "DoesNotExist"):
            raise ContractError(
                "Unsupported model placement selector; cannot prove cluster safety."
            )
    return True


def cluster_guard(provider: Any, current: dict[str, Any], updated: dict[str, Any]) -> bool:
    before = current.get("metadata", {}).get("labels", {})
    after = updated.get("metadata", {}).get("labels", {})
    if is_protected("cluster", current["id"]) or before.get("local-cluster") == "true":
        raise AgError("The management hub is protected.")
    models = provider.items("Models") if before != after else []
    affected = []
    for model in models:
        selector = model.get("spec", {}).get("placement", {}).get("labelSelector")
        if not selector:
            # An incomplete placement cannot establish that withdrawing capacity is safe.
            if any(before.get(k) != after.get(k) for k in ("ai-grid/enabled", "ai-grid/role")):
                affected.append(model["id"])
            continue
        if selector_matches(before, selector) and not selector_matches(after, selector):
            affected.append(model["id"])
    capacity_changed = any(
        before.get(k) != after.get(k) for k in ("ai-grid/enabled", "ai-grid/role")
    )
    disruptive = bool(capacity_changed or affected)
    if disruptive:
        if affected:
            raise AgError(
                "Cluster label update withdraws deployed model placement; "
                "withdraw those models first."
            )
        if before.get("ai-grid/role") in ("ingress", "combined"):
            others = [
                c
                for c in provider.items("Clusters")
                if c["id"] != current["id"]
                and c.get("metadata", {}).get("labels", {}).get("ai-grid/enabled") == "true"
                and c.get("metadata", {}).get("labels", {}).get("ai-grid/role")
                in ("ingress", "combined")
                and c.get("status", {}).get("available") is True
            ]
            if not others:
                raise AgError("The last available ingress is protected.")
    return bool(disruptive)


def provider_resource_command(args: argparse.Namespace) -> None:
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
        items = catalog_items(provider, service, args.name)
        if args.kind == "provider-clusters":
            render(items, args.output)
            return
        if not args.name:
            raise AgError("Patch requires an exact resource name or ID.")
        try:
            raw = args.patch_file.read_text() if args.patch_file else args.patch
            patch = json.loads(raw)
        except (OSError, ValueError):
            raise AgError("Cannot read a valid JSON patch.") from None
        current = items[0]
        if service == "Tenants" and is_protected(
            "organization", str(current.get("metadata", {}).get("name", ""))
        ):
            raise AgError("Seeded/shared organizations are protected.")
        updated, mask = prepare(service, current, patch)
        if service == "Models" and "placement" in patch.get("spec", {}):
            check_model_placement(provider, updated)
        disruptive = service == "Clusters" and cluster_guard(provider, current, updated)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        summary = {
            "status": "preview",
            "id": current["id"],
            "fields": mask,
            "version": current["metadata"]["version"],
            "patch_sha256": digest,
        }
        # No raw patch in output/audit: runtime settings can contain credentials.
        deferred = args.output == "json" and not args.dry_run and (args.apply or args.interactive)
        render(summary, args.output, stream=sys.stderr if deferred else sys.stdout)
        apply = args.apply
        if args.interactive and not args.dry_run and not apply:
            apply = input("Apply this patch? [y/N]: ").strip().lower() in ("y", "yes")
        if not apply or args.dry_run:
            if deferred:
                render(summary, args.output)
            return
        if disruptive:
            confirmation = args.confirm_cluster
            if not confirmation and args.interactive:
                confirmation = input(f"Type cluster name {current['id']} to confirm: ").strip()
            if confirmation != current["id"]:
                raise AgError("Disruptive updates require --confirm-cluster with exact name.")
        event(
            "provider_patch",
            resource=service,
            target=current["id"],
            fields=mask,
            patch_sha256=digest,
            version=current["metadata"]["version"],
        )
        response = provider.call(
            service, "Update", {"object": updated, "updateMask": mask, "lock": True}
        )
        if not response or response.get("object", {}).get("id") != current["id"]:
            raise AgError("Update response did not verify the target; inspect before retrying.")
        verified = catalog_items(provider, service, current["id"])[0]
        from ai_grid_e2e.patching import verify_patch

        verify_patch(updated, verified, mask)
        render(
            {
                "status": "saved",
                "id": verified["id"],
                "version": verified.get("metadata", {}).get("version"),
                "note": "Catalog saved; serving convergence must be checked separately.",
            },
            args.output,
        )
