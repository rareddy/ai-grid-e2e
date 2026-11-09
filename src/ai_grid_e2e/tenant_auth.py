"""CLI tenant-selection and login prompts; connection logic lives in tenant_connection."""

import argparse
from dataclasses import replace

from ai_grid_e2e.cluster_discovery import oc
from ai_grid_e2e.command_context import command_context, invocation
from ai_grid_e2e.configuration import (
    add_common_arguments,
    load_environment,
    resolve_gateway,
)
from ai_grid_e2e.environment import Environment
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.tenant_access import TenantOverrides, resolve_tenant
from ai_grid_e2e.tenant_connection import _user_connection as _user_connection
from ai_grid_e2e.tenant_connection import browser_credentials as browser_credentials
from ai_grid_e2e.tenant_connection import browser_error as browser_error
from ai_grid_e2e.tenant_connection import user_connection as user_connection
from ai_grid_e2e.tenant_connection import wait_for_login as wait_for_login
from ai_grid_e2e.tenant_target import TenantTarget


def tenant_arguments(command: argparse.ArgumentParser) -> None:
    add_common_arguments(
        command,
        "interactive",
        "environment",
        "environment_context",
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
        "login_timeout",
        "insecure",
        "user_token_env",
        "discovery_context",
    )


def settings(args: argparse.Namespace) -> TenantTarget:
    args = invocation(args)
    if args.state.tenant_target is not None:
        return args.state.tenant_target
    environment = load_environment(args)
    config = dict(environment.tenant) if environment else {}
    management = getattr(args, "kind", None) == "browser-session" and args.verb != "login"
    if args.session and args.user_token_env:
        raise AgError("Select a browser --session or --user-token-env, not both.")
    if args.session and args.ephemeral:
        raise AgError("Select a named --session or --ephemeral, not both.")
    if args.interactive and not management:
        from ai_grid_e2e.login_prompt import interactive_login_details

        args = interactive_login_details(args, config, config.get("identities", {}))
    if not (
        args.tenant_url
        or config.get("url")
        or args.discovery_context
        or config.get("discovery_context")
    ):
        if args.interactive:
            args = args.with_options(tenant_url=resolve_gateway(args, config))
    if management or config.get("manual_login"):
        config["identities"] = {}
    selected = resolve_tenant(
        replace(
            environment or Environment([]),
            tenant=config,
            source=args.environment.resolve(),
            selected_context=args.environment_context,
        ),
        TenantOverrides(
            url=args.tenant_url,
            ca_file=args.tenant_ca_file,
            session=args.session,
            username=args.username,
            password_env=args.password_env,
            login_origin=args.login_origin,
            login_idp=args.login_idp,
            browser=args.browser,
            user_token_env=args.user_token_env,
            discovery_context=args.discovery_context,
            headed=args.headed,
            ephemeral=args.ephemeral,
            insecure=args.insecure,
            login_timeout=args.login_timeout,
        ),
        read_routes=oc,
    )
    command_context(args).tenant_target = selected
    return selected


def browser_login_replay(args: argparse.Namespace) -> list[str]:
    args = invocation(args)
    result = []
    for name in ("username", "password_env", "login_origin", "login_idp", "browser"):
        value = getattr(args, name)
        if value:
            result += ["--" + name.replace("_", "-"), value]
    if args.headed:
        result += ["--headed"]
    return result
