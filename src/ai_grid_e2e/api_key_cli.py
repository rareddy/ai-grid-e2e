"""Tenant API-key commands: user SSO, never cluster-admin authentication."""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from ai_grid_e2e.api_keys import key_receipts, mint, revoke
from ai_grid_e2e.audit import event
from ai_grid_e2e.cli_support import tenant_replay_arguments
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError, ContractError
from ai_grid_e2e.mutations import Confirmation, run_mutation
from ai_grid_e2e.ownership import ReceiptStore
from ai_grid_e2e.private_files import secrets_root, state_root
from ai_grid_e2e.tenant import TenantAPI
from ai_grid_e2e.tenant_auth import (
    settings,
    tenant_arguments,
    user_connection,
)


def api_key_arguments(command: argparse.ArgumentParser, *, creating: bool) -> None:
    command.add_argument("name", nargs="?", help="Key name (or key ID for removal)")
    tenant_arguments(command)
    writes = command.add_mutually_exclusive_group()
    writes.add_argument("--apply", action="store_true")
    writes.add_argument("--dry-run", action="store_true")
    command.add_argument(
        "--state-dir",
        type=Path,
        default=None,
        help="Ownership directory (default: AG_STATE_DIR/api-keys or .state/api-keys)",
    )
    add_common_arguments(command, "output")
    if creating:
        command.add_argument("--subscription", help="Exact accessible subscription_id_header")
        command.add_argument(
            "--expires-in", default="30d", help="Positive duration, e.g. 8h or 30d"
        )
        command.add_argument("--description", default="")
        command.add_argument(
            "--secret-file", type=Path, help="Private key output; a new mode-0600 file by default"
        )
        command.add_argument(
            "--overwrite-secret-file",
            action="store_true",
            help="Replace an existing private output file when minting a new key",
        )
    else:
        command.add_argument("--confirm-api-key", help="Exact key ID to confirm revocation for CI")


def emit(value: dict[str, Any], output: str) -> None:
    event("api_key_summary", summary=value)
    print(
        json.dumps(value, indent=2)
        if output == "json"
        else "\n".join(f"{key}: {item}" for key, item in value.items())
    )


def api_key_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    if not args.name and args.interactive:
        args = args.with_options(name=input("API key name or ID: ").strip())
    if not args.name or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", args.name):
        raise AgError(
            "Provide a key name using 1-128 letters, digits, dots, dashes or underscores."
        )
    args = args.with_options(state_dir=args.state_dir or state_root() / "api-keys")
    config = settings(args)
    with user_connection(config, interactive=args.interactive) as api:
        # Serialize this user's local operations; different users/environments remain independent.
        with key_receipts(api, args.state_dir).locked() as inventory:
            execute(args, api, inventory)


def execute(args: argparse.Namespace, api: TenantAPI, inventory: ReceiptStore) -> None:
    args = invocation(args)
    keys = api.keys()
    creating = args.verb == "create"
    matches = [
        key
        for key in keys
        if key.get("name") == args.name or (not creating and key["id"] == args.name)
    ]
    if len(matches) > 1:
        raise AgError("Multiple keys match; use a unique name or exact ID for removal.")
    key = matches[0] if matches else None
    if key and not inventory.owned(key):
        raise AgError("Matching key lacks this signed-in user's utility ownership inventory.")
    body: dict[str, Any] = {}
    if creating:
        subscriptions = api.subscriptions()
        names = sorted({item["subscription_id_header"] for item in subscriptions})
        if not args.subscription and args.interactive:
            print(
                "Available subscriptions:\n" + "\n".join("  " + name for name in names),
                file=sys.stderr,
            )
            args = args.with_options(subscription=input("Subscription: ").strip())
        if args.subscription not in names:
            raise AgError("Choose an accessible subscription with --subscription.")
        duration = re.fullmatch(r"([1-9][0-9]*)([smhd])", args.expires_in)
        if not duration:
            raise AgError("--expires-in must be a positive integer followed by s, m, h or d.")
        seconds = int(duration[1]) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[duration[2]]
        limits = api.request("GET", "/api-keys-config" if api.portal else "/api-keys/config")
        maximum = limits["max_expiration_days"]
        if maximum > 0 and seconds > maximum * 86400:
            raise AgError(f"Expiration exceeds this deployment's {maximum}-day maximum.")
        if key and (key.get("subscription") != args.subscription or key.get("status") != "active"):
            raise AgError("Existing key differs or is inactive; use a new key name.")
        body = {
            "name": args.name,
            "subscription": args.subscription,
            "expiresIn": args.expires_in,
            "description": args.description,
        }
    summary = {
        "status": "preview",
        "tenant_url": api.origin,
        "user_subject": api.identity["sub"],
        "action": "create" if creating else "revoke",
        "name": args.name,
        "id": key["id"] if key else None,
        "tls_verification": not args.insecure,
    }
    if creating:
        summary["subscription"] = args.subscription
        if not key:
            summary["secret_file"] = str(args.secret_file or secrets_root() / (args.name + ".key"))
            summary["overwrite_secret_file"] = args.overwrite_secret_file
    resolved = [args.verb, "api-key", args.name, "--tenant-url", api.origin]
    resolved += tenant_replay_arguments(args)
    resolved += ["--state-dir", str(args.state_dir)]
    if creating:
        resolved += [
            "--subscription",
            args.subscription,
            "--expires-in",
            args.expires_in,
            "--description",
            args.description,
        ]
        if args.secret_file:
            resolved += ["--secret-file", str(args.secret_file)]
        if args.overwrite_secret_file:
            resolved += ["--overwrite-secret-file"]

    def apply_changes() -> dict[str, Any]:
        if creating and not key:
            output = args.secret_file or secrets_root() / (args.name + ".key")
            result = mint(
                api, inventory, body, output, overwrite_secret_file=args.overwrite_secret_file
            )
        elif creating:
            if key is None:
                raise ContractError("Existing API-key metadata is missing.")
            result = {
                "status": "unchanged",
                "id": key["id"],
                "warning": "Secret is available only in its original file; it cannot be retrieved.",
            }
        elif key:
            result = revoke(api, inventory, key)
        else:
            result = {"status": "absent-or-inaccessible", "name": args.name}
        return result

    run_mutation(
        args,
        summary,
        apply=apply_changes,
        replay_arguments=lambda execute: resolved + ["--apply" if execute else "--dry-run"],
        render=emit,
        confirmation=Confirmation("api-key", key["id"], args.confirm_api_key)
        if not creating and key
        else None,
    )
