"""Safe, caller-scoped key metadata. One-time secrets cannot be retrieved."""

import argparse

from ai_grid_e2e.audit import event
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.rendering import Column, print_items
from ai_grid_e2e.tenant_auth import settings, user_connection

KEY_FIELDS = {
    "id",
    "name",
    "username",
    "subscription",
    "tenant",
    "groups",
    "creationDate",
    "expirationDate",
    "status",
    "lastUsedAt",
    "ephemeral",
}


KEY_COLUMNS: tuple[Column, ...] = (
    ("NAME", lambda item: item.get("name")),
    ("ID", lambda item: item["id"]),
    ("SUBSCRIPTION", lambda item: item.get("subscription")),
    ("STATUS", lambda item: item.get("status")),
    ("EXPIRES", lambda item: item.get("expirationDate")),
    ("LAST USED", lambda item: item.get("lastUsedAt")),
)


def key_catalog_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    config = settings(args)
    with user_connection(config, interactive=args.interactive) as api:
        keys = api.keys()
        if args.name:
            keys = [k for k in keys if args.name in (k["id"], k.get("name"))]
            if len(keys) > 1:
                raise AgError("Key name is ambiguous; use its exact ID.")
        safe = [{k: v for k, v in item.items() if k in KEY_FIELDS} for item in keys]
        event("tenant_keys_listed", user_subject=api.identity["sub"], count=len(safe))
        print_items(
            safe,
            args.output,
            kind="api-key",
            columns=KEY_COLUMNS,
            name=lambda item: item.get("name") or item["id"],
            exact=args.name,
        )
