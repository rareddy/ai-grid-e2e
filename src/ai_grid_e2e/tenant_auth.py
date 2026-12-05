"""CLI tenant-selection and login prompts; connection logic lives in tenant_connection."""

import argparse
from dataclasses import replace
from typing import Any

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

# Sign-in options belong to ``ag login`` alone: tenant resource commands reuse a
# session signed in with it, or an end-user token reference, and never sign in.
LOGIN_OPTIONS = (
    "username",
    "password_env",
    "login_origin",
    "login_idp",
    "browser",
    "headed",
    "login_timeout",
)


def tenant_arguments(command: argparse.ArgumentParser, *, login: bool = False) -> None:
    add_common_arguments(
        command,
        "interactive",
        "environment",
        "environment_context",
        "tenant_url",
        "tenant_ca_file",
        "session",
        *(LOGIN_OPTIONS if login else ()),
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
    login = args.verb == "login"
    if args.session and args.user_token_env:
        raise AgError("Select a browser --session or --user-token-env, not both.")
    if args.interactive and login:
        from ai_grid_e2e.login_prompt import interactive_login_details

        def live(session: str) -> bool:
            return session_is_live(args, environment, dict(config), session)

        args = interactive_login_details(args, config, config.get("identities", {}), live)
    if not (
        args.tenant_url
        or config.get("url")
        or args.discovery_context
        or config.get("discovery_context")
    ):
        if args.interactive:
            args = args.with_options(tenant_url=resolve_gateway(args, config))
    if not login or config.get("manual_login"):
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
            **{
                name: value
                for name in LOGIN_OPTIONS
                if (value := getattr(args, name, None)) is not None
            },
            user_token_env=args.user_token_env,
            discovery_context=args.discovery_context,
            insecure=args.insecure,
        ),
        read_routes=oc,
    )
    command_context(args).tenant_target = selected
    return selected


def session_is_live(
    args: argparse.Namespace, environment: Environment | None, config: dict[str, Any], session: str
) -> bool:
    """Whether the named browser session is already signed in, without prompting or login."""
    from ai_grid_e2e.browser_sessions import session_inventory

    if not (args.tenant_url or config.get("url")):
        return False
    try:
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
                session=session,
                insecure=args.insecure,
            ),
            read_routes=oc,
        )
        items = session_inventory(selected)
    except AgError:
        return False
    return any(item["session"] == session and item["state"] == "authenticated" for item in items)
