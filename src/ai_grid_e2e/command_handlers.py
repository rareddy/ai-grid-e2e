"""CLI dispatch registry; domain helpers never depend on this module."""

import argparse
from importlib import import_module

from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.errors import ContractError

HANDLERS = {
    "api-key": ("api_key_cli", "api_key_command"),
    "realm": ("realm_cli", "realm_command"),
    "group": ("realm_cli", "group_command"),
    "user": ("realm_cli", "user_command"),
    "subscription": ("subscription_cli", "subscription_command"),
    "organization": ("organization_cli", "organization_command"),
    "model": ("model_cli", "model_command"),
    "browser-session": ("session_cli", "session_command"),
    "tenant-models": ("tenant_model_cli", "tenant_models_command"),
    "tenant-subscriptions": ("tenant_subscription_cli", "tenant_subscriptions_command"),
    "provider-organizations": ("catalog_cli", "provider_catalog_command"),
    "provider-patch": ("resource_cli", "provider_resource_command"),
    "provider-clusters": ("resource_cli", "provider_resource_command"),
    "provider-members": ("resource_cli", "provider_resource_command"),
    "directory-read": ("directory_cli", "directory_command"),
    "directory-patch": ("directory_cli", "directory_command"),
    "key-catalog": ("key_catalog_cli", "key_catalog_command"),
    "inference": ("query_cli", "query_command"),
    "provider-usage": ("usage_cli", "usage_command"),
}


def invoke(args: argparse.Namespace) -> None:
    args = invocation(args)
    if args.kind in ("tenant-models", "tenant-subscriptions", "provider-organizations"):
        from ai_grid_e2e.catalog_cli import provider_catalog_command, validate_catalog_access

        validate_catalog_access(args)
        if args.access == "provider":
            provider_catalog_command(args)
            return
    if args.kind not in HANDLERS:
        raise ContractError("Command has no registered handler.")
    module, function = HANDLERS[args.kind]
    getattr(import_module("ai_grid_e2e." + module), function)(args)
