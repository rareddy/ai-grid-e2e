"""Shared provider authentication and Route discovery, independent of Keycloak."""

import argparse
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from ai_grid_e2e.cli_support import prompt
from ai_grid_e2e.configuration import load_environment
from ai_grid_e2e.errors import AgError, ConfigError
from ai_grid_e2e.provider import Provider
from ai_grid_e2e.provider_access import ProviderOverrides, open_provider, resolve_provider


@contextmanager
def provider_connection(args: argparse.Namespace) -> Iterator[Provider]:
    """CLI adapter; the library accepts Environment plus explicit overrides."""
    environment = getattr(args, "provider_environment", None)
    if not hasattr(args, "provider_target"):
        environment = load_environment(args)
    configured = environment.provider if environment else {}
    context = args.provider_context or configured.get("context", args.context)
    if not context and not (args.provider_url or configured.get("url")) and args.interactive:
        args.provider_url = prompt("Provider console HTTPS URL")
    overrides = ProviderOverrides(
        context=context,
        url=args.provider_url,
        namespace=args.provider_namespace,
        route=args.provider_route,
        ca_file=args.provider_ca_file,
        token_env=args.provider_token_env,
        kubeconfig=getattr(args, "original_kubeconfig", None) or args.kubeconfig,
    )
    target = getattr(args, "provider_target", None)
    if target is None:
        target = resolve_provider(environment, overrides)
    args.provider_context = target.context
    args.provider_namespace, args.provider_route = target.namespace, target.route
    args.provider_ca_file, args.provider_token_env = target.ca_file, target.token_env
    with open_provider(environment, target) as provider:
        args.provider_url = provider.base
        yield provider


def resolve_provider_target(args: argparse.Namespace) -> None:
    """Resolve a provider host without discovering or authenticating to Keycloak."""
    if args.interactive and not sys.stdin.isatty():
        raise AgError("Interactive mode requires a terminal; use flags for CI.")
    environment = load_environment(args)
    if args.context and args.provider_context and args.context != args.provider_context:
        raise AgError("--context and --provider-context must identify the same provider host.")
    if environment:
        args.environment_context = environment.selected_context
    overrides = ProviderOverrides(
        context=args.provider_context or args.context,
        cluster=args.cluster,
        url=args.provider_url,
        namespace=args.provider_namespace,
        route=args.provider_route,
        ca_file=args.provider_ca_file,
        token_env=args.provider_token_env,
        kubeconfig=args.kubeconfig,
    )
    try:
        target = resolve_provider(environment, overrides)
    except ConfigError:
        configured = environment.provider if environment else {}
        if not args.interactive or any(
            (
                overrides.context,
                overrides.cluster,
                overrides.url,
                configured.get("context"),
                configured.get("url"),
            )
        ):
            raise
        entered = prompt("Provider hosting context or HTTPS URL")
        overrides = replace(
            overrides,
            **({"url": entered} if entered.startswith("https://") else {"context": entered}),
        )
        target = resolve_provider(environment, overrides)
    args.provider_target = target
    args.provider_environment = environment
    args.provider_context = target.context
    args.provider_url = target.url
    args.provider_namespace, args.provider_route = target.namespace, target.route
    args.provider_ca_file, args.provider_token_env = target.ca_file, target.token_env
    # Shared transport establishes an isolated connection for this context, including
    # environment-supplied credentials and API-server identity verification.
    args.context = None
    args.original_kubeconfig = args.kubeconfig
    args.kubeconfig = str(args.kubeconfig.expanduser().resolve()) if args.kubeconfig else None
    if args.kubeconfig and not Path(args.kubeconfig).is_file():
        raise AgError("The selected kubeconfig file does not exist.")
