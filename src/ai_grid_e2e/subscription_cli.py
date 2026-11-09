"""Organization-first interactive and unattended subscription commands."""

import argparse
import sys
from contextlib import ExitStack, redirect_stdout

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.cli_support import (
    ask,
    confirm_removal,
    prompt,
    replay_arguments,
    show,
)
from ai_grid_e2e.configuration import section_settings
from ai_grid_e2e.directory_cli import keycloak_connection, resolve_target
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.group_picker import select_groups
from ai_grid_e2e.keycloak.transport import Keycloak
from ai_grid_e2e.provider import Provider
from ai_grid_e2e.provider_cli import provider_connection, resolve_provider_target
from ai_grid_e2e.subscriptions import (
    SubscriptionOptions,
    apply_subscription,
    organization_context,
    plan_subscription,
    remove_subscription,
)


def collect_subscription(
    args: argparse.Namespace, kc: Keycloak | None, provider: Provider
) -> SubscriptionOptions:
    creating = args.verb == "create"
    context = organization_context(
        kc,
        args.organization,
        args.shared_realm,
        provider=provider,
        realm=args.realm,
        groups=creating,
    )
    org = context["organization"]
    print(f"Organization: {org.get('name', org.get('alias'))} ({org['id']})", file=sys.stderr)
    if context["realm"]:
        print("Company realm: " + context["realm"], file=sys.stderr)
    if not args.name:
        if not args.interactive:
            raise AgError("Provide a subscription NAME or use --interactive.")
        args.name = prompt("Subscription name")
    if not creating:
        return SubscriptionOptions(
            args.name, org["id"], shared_realm=args.shared_realm, realm=args.realm
        )
    if args.interactive:
        if args.group is None:
            names = sorted(name for name in context["groups"] if "/" not in name)
            if len(names) != len(context["groups"]):
                print(
                    "The provider supports bare group names; nested paths are excluded.",
                    file=sys.stderr,
                )
            args.group = list(select_groups(names, ask))
        if not args.group:
            raise AgError("No groups selected; define company groups with ag create group first.")
        if args.model is None:
            models = sorted({model["id"] for model in provider.items("Models")})
            print("Available provider models:", file=sys.stderr)
            for model in models:
                print("  - " + model, file=sys.stderr)
            args.model = []
            for model in models:
                while True:
                    answer = ask(f"Include {model}? [y/N]: ").strip().lower()
                    if answer in ("", "n", "no", "y", "yes"):
                        if answer in ("y", "yes"):
                            args.model.append(model)
                        break
                    print("Enter yes or no.", file=sys.stderr)
        if not args.model:
            raise AgError("No models selected; choose a model from the provider catalog.")
        if not args.unlimited:
            if args.token_limit is None:
                value = prompt("Token limit per model (or unlimited)")
                if value.lower() == "unlimited":
                    args.unlimited = True
                else:
                    try:
                        args.token_limit = int(value)
                    except ValueError:
                        raise AgError("Token limit must be an integer or unlimited.") from None
            if not args.unlimited and args.window is None:
                args.window = prompt("Token window", "1m")
    return SubscriptionOptions(
        args.name,
        org["id"],
        groups=tuple(args.group or []),
        models=tuple(args.model or []),
        token_limit=args.token_limit,
        window=args.window,
        unlimited=args.unlimited,
        priority=args.priority,
        description=args.description,
        realm=context["realm"],
        shared_realm=args.shared_realm,
    )


def subscription_command(args: argparse.Namespace) -> None:
    if args.interactive and not sys.stdin.isatty():
        raise AgError("Interactive mode requires a terminal; use flags for CI.")
    if not args.organization:
        if not args.interactive:
            raise AgError("Provide --organization with the organization's name, alias, or ID.")
        args.organization = prompt("Organization name or alias")
    keycloak_context = args.context
    keycloak_cluster = args.cluster
    keycloak_kubeconfig = args.kubeconfig
    if args.verb == "create":
        configured_provider = section_settings(args, "provider")
        if (
            args.provider_context
            or args.provider_url
            or configured_provider.get("context")
            or configured_provider.get("url")
        ):
            args.context = None
            args.cluster = None
    resolve_provider_target(args)
    with ExitStack() as stack:
        provider = stack.enter_context(provider_connection(args))
        kc = None
        warnings: list[str] = []
        if args.verb == "create":
            args.context = keycloak_context
            args.cluster = keycloak_cluster
            args.kubeconfig = keycloak_kubeconfig
            resolve_target(args, stack)
            kc, warnings = stack.enter_context(keycloak_connection(args, read_only=True))
        else:
            args.shared_realm = args.shared_realm or "saas"
        options = collect_subscription(args, kc, provider)
        removing = args.verb == "remove"
        allow_unmanaged = getattr(args, "allow_unmanaged", False)
        plan = plan_subscription(
            kc, provider, options, removing=removing, allow_unmanaged=allow_unmanaged
        )
        org = plan.state["organization"]
        target = (org.get("alias") or org.get("name") or org["id"]) + "/" + options.name
        extra = {
            "warnings": warnings + plan.warnings,
            "context": args.context,
            "namespace": args.namespace,
        }
        if removing:
            extra["confirmation_target"] = target
        summary = {"status": "preview", **plan.summary(), **extra}
        event("plan", summary=summary)
        apply = args.apply
        offered = args.interactive and not args.dry_run and bool(plan.actions)
        deferred = args.output == "json" and (apply or offered)
        if not deferred:
            show(summary, args.output)
        elif offered or (removing and plan.actions and not args.confirm_subscription):
            with redirect_stdout(sys.stderr):
                show(summary, "text")
        if removing and (apply or offered) and plan.actions:
            confirm_removal(args, target)
            apply = True
        elif offered and not apply:
            apply = ask("Apply these changes? [y/N]: ").strip().lower() in ("y", "yes")
        event(
            "execution",
            apply=apply,
            target={
                "provider_url": provider.base,
                "organization_id": plan.state["organization"]["id"],
            },
            **replay(
                replay_arguments(args, options, apply=apply)
                if kc
                else [
                    "remove",
                    "subscription",
                    options.name,
                    "--organization",
                    options.organization,
                    "--provider-url",
                    provider.base,
                    "--environment",
                    str(args.environment),
                    *(
                        ["--environment-context", args.environment_context]
                        if args.environment_context
                        else []
                    ),
                    *(
                        ["--provider-context", args.provider_context]
                        if args.provider_context
                        else []
                    ),
                    *(
                        ["--provider-ca-file", args.provider_ca_file]
                        if args.provider_ca_file
                        else []
                    ),
                    *(
                        ["--provider-token-env", args.provider_token_env]
                        if args.provider_token_env
                        else []
                    ),
                    *(
                        ["--kubeconfig", str(args.original_kubeconfig)]
                        if args.original_kubeconfig
                        else []
                    ),
                    *(["--allow-unmanaged"] if allow_unmanaged else []),
                    "--apply" if apply and not args.dry_run else "--dry-run",
                ]
            ),
        )
        if apply and not args.dry_run:
            result = (
                remove_subscription(kc, provider, options, allow_unmanaged=allow_unmanaged)
                if removing
                else apply_subscription(kc, provider, options)
            )
            show({**result, **extra}, args.output)
        elif deferred:
            show(summary, args.output)
        elif args.output != "json" and plan.actions:
            print("Preview only. Re-run with --apply to execute the listed changes.")
