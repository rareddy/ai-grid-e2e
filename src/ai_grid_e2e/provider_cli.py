"""CLI provider selection; parsed options and directory selections stay unchanged."""

import argparse
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from ai_grid_e2e.cli_support import prompt
from ai_grid_e2e.command_context import Invocation, invocation
from ai_grid_e2e.configuration import load_environment
from ai_grid_e2e.errors import AgError, ConfigError
from ai_grid_e2e.provider import Provider
from ai_grid_e2e.provider_access import ProviderOverrides, open_provider, resolve_provider


@contextmanager
def provider_connection(args: argparse.Namespace) -> Iterator[Provider]:
    selected = resolve_provider_target(args)
    state = selected.state
    target = state.provider_target
    if target is None:
        raise AgError("Provider target was not resolved.")
    with open_provider(state.environment, target) as provider:
        # Route discovery happens during connection; retain its resolved URL for replay.
        state.provider_target = replace(target, url=provider.base)
        yield provider


def resolve_provider_target(
    args: argparse.Namespace, *, directory_selection: bool = False
) -> Invocation:
    """Resolve once without changing the options used to select the directory."""
    args = invocation(args)
    if args.state.provider_target is not None:
        return args
    environment = load_environment(args)
    args.state.environment = environment
    configured = environment.provider if environment else {}
    # Subscription creation's hosting flags select Keycloak when CPA has its own host.
    separate_directory = (
        directory_selection
        and getattr(args, "kind", None) == "subscription"
        and args.verb == "create"
        and any(
            (
                args.provider_context,
                args.provider_url,
                configured.get("context"),
                configured.get("url"),
            )
        )
    )
    context = None if separate_directory else args.options.get("context")
    cluster = None if separate_directory else args.options.get("cluster")
    if context and args.provider_context and context != args.provider_context:
        raise AgError("--context and --provider-context must identify the same provider host.")
    kubeconfig = args.state.original_kubeconfig
    if kubeconfig:
        kubeconfig = str(Path(kubeconfig).expanduser().resolve())
        if not Path(kubeconfig).is_file():
            raise AgError("The selected kubeconfig file does not exist.")
    overrides = ProviderOverrides(
        context=args.provider_context or context,
        cluster=cluster,
        url=args.provider_url,
        namespace=args.provider_namespace,
        route=args.provider_route,
        ca_file=args.provider_ca_file,
        token_env=args.provider_token_env,
        identity=args.provider_identity,
        kubeconfig=str(kubeconfig) if kubeconfig else None,
    )
    try:
        target = resolve_provider(environment, overrides)
    except ConfigError:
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
    args.state.provider_target = target
    return args
