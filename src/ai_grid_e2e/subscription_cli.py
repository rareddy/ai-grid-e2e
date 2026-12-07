"""Organization-first interactive and unattended subscription commands."""

import argparse
import re
import sys
from contextlib import ExitStack
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.cli_support import (
    ask,
    ask_yes_no,
    prompt,
    show,
)
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.directory_cli import keycloak_connection, resolve_target
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.group_picker import select_groups
from ai_grid_e2e.keycloak.subscription_groups import discover_subscription_groups
from ai_grid_e2e.keycloak.transport import Keycloak
from ai_grid_e2e.mutations import Confirmation, run_mutation
from ai_grid_e2e.provider import Provider
from ai_grid_e2e.provider_cli import provider_connection, resolve_provider_target
from ai_grid_e2e.subscriptions import (
    SubscriptionOptions,
    apply_subscription,
    organization_context,
    plan_subscription,
    remove_subscription,
)


def subscription_arguments(command: argparse.ArgumentParser, *, creating: bool) -> None:
    command.add_argument(
        "--organization",
        help="Exact organization name, alias, or ID; collected first interactively",
    )
    add_common_arguments(
        command,
        "provider_url",
        "provider_context",
        "provider_namespace",
        "provider_route",
        "provider_ca_file",
        "provider_token_env",
        "provider_identity",
    )
    if creating:
        command.add_argument(
            "--realm", help="Disambiguate the linked company realm for --groups-from-keycloak"
        )
        command.add_argument(
            "--groups-from-keycloak",
            action="store_true",
            help="Discover/validate group choices using the linked Keycloak realm (read-only)",
        )
        command.add_argument(
            "--group",
            action="append",
            metavar="NAME",
            help="Company group name; repeat for each",
        )
        command.add_argument(
            "--model",
            action="append",
            metavar="ID",
            help="Provider catalog model ID; repeat for each",
        )
        command.add_argument(
            "--token-limit", type=int, help="Token budget per model for the selected window"
        )
        command.add_argument("--window", help="Token window, e.g. 1m or 2h")
        command.add_argument(
            "--unlimited", action="store_true", help="Explicit access without token budgets"
        )
        command.add_argument("--priority", type=int, default=0)
        command.add_argument("--description")
    else:
        command.add_argument(
            "--confirm-subscription",
            metavar="ORGANIZATION_ALIAS/NAME",
            help="Exact target printed in preview; required for CI",
        )
        command.add_argument(
            "--allow-unmanaged",
            action="store_true",
            help="Allow removal of a reviewed subscription without a utility ownership marker",
        )


def replay_arguments(
    args: argparse.Namespace, options: SubscriptionOptions, *, apply: bool
) -> list[str]:
    args = invocation(args)
    result = [
        args.verb,
        args.kind,
        options.name,
        "--organization",
        options.organization,
        *args.replay_flags("provider"),
        "--apply" if apply else "--dry-run",
    ]
    if args.verb == "create" and args.groups_from_keycloak:
        result += ["--groups-from-keycloak", *args.replay_flags("directory")]
        result += ["--shared-realm", options.shared_realm]
    if options.realm is not None:
        result += ["--realm", options.realm]
    if args.verb == "create":
        for group in options.groups:
            result += ["--group", group]
        for model in options.models:
            result += ["--model", model]
        result += ["--priority", str(options.priority)]
        if options.unlimited:
            result += ["--unlimited"]
        else:
            result += [
                "--token-limit",
                str(options.token_limit),
                "--window",
                str(options.window),
            ]
        if options.description is not None:
            result += ["--description", options.description]
    elif args.allow_unmanaged:
        result += ["--allow-unmanaged"]
    return result


def collect_subscription(
    args: argparse.Namespace, kc: Keycloak | None, provider: Provider
) -> SubscriptionOptions:
    args = invocation(args)
    creating = args.verb == "create"
    context = organization_context(provider, args.organization)
    context.update(realm=None, groups={})
    if creating and args.groups_from_keycloak:
        if kc is None:
            raise AgError("--groups-from-keycloak requires read-only Keycloak access.")
        context.update(
            discover_subscription_groups(
                kc, context["organization"], args.shared_realm, realm=args.realm
            )
        )
    org = context["organization"]
    print(f"Organization: {org.get('name', org.get('alias'))} ({org['id']})", file=sys.stderr)
    if context["realm"]:
        print("Company realm: " + context["realm"], file=sys.stderr)
    if not args.name:
        if not args.interactive:
            raise AgError("Provide a subscription NAME or use --interactive.")
        args = args.with_options(name=prompt("Subscription name"))
    if not creating:
        return SubscriptionOptions(args.name, org["id"], shared_realm=args.shared_realm)
    if args.interactive:
        if args.group is None:
            if args.groups_from_keycloak:
                names = sorted(name for name in context["groups"] if "/" not in name)
                if len(names) != len(context["groups"]):
                    print(
                        "The provider supports bare group names; nested paths are excluded.",
                        file=sys.stderr,
                    )
                args = args.with_options(group=list(select_groups(names, ask)))
            else:
                entered = prompt("AI Grid Tenant User groups (comma-separated names)")
                args = args.with_options(
                    group=list(dict.fromkeys(re.split(r"[,\s]+", entered.strip())))
                    if entered.strip()
                    else []
                )
        if not args.group:
            raise AgError(
                "No groups selected; provide --group NAME or enter group names interactively."
            )
        if args.model is None:
            models = sorted({model["id"] for model in provider.items("Models")})
            print("Available provider models:", file=sys.stderr)
            for model in models:
                print("  - " + model, file=sys.stderr)
            args = args.with_options(model=[])
            for model in models:
                if ask_yes_no(f"Include {model}?", ask):
                    args = args.with_options(model=[*args.model, model])
        if not args.model:
            raise AgError("No models selected; choose a model from the provider catalog.")
        if not args.unlimited:
            if args.token_limit is None:
                value = prompt("Token limit per model (or unlimited)")
                if value.lower() == "unlimited":
                    args = args.with_options(unlimited=True)
                else:
                    try:
                        args = args.with_options(token_limit=int(value))
                    except ValueError:
                        raise AgError("Token limit must be an integer or unlimited.") from None
            if not args.unlimited and args.window is None:
                args = args.with_options(window=prompt("Token window", "1m"))
    if args.groups_from_keycloak:
        missing = set(args.group or ()) - context["groups"].keys()
        if missing:
            raise AgError(
                "Group definitions are missing from this organization's realm: "
                + ", ".join(sorted(missing))
            )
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
    args = invocation(args)
    if not args.organization:
        if not args.interactive:
            raise AgError("Provide --organization with the organization's name, alias, or ID.")
        args = args.with_options(organization=prompt("Organization name or alias"))
    discover_groups = args.verb == "create" and args.groups_from_keycloak
    resolve_provider_target(args, directory_selection=discover_groups)
    with ExitStack() as stack:
        provider = stack.enter_context(provider_connection(args))
        kc = None
        warnings: list[str] = []
        if discover_groups:
            resolve_target(args)
            kc, warnings = stack.enter_context(keycloak_connection(args, read_only=True))
        else:
            args = args.with_options(shared_realm=args.shared_realm or "saas")
        options = collect_subscription(args, kc, provider)
        removing = args.verb == "remove"
        allow_unmanaged = getattr(args, "allow_unmanaged", False)
        plan = plan_subscription(
            provider, options, removing=removing, allow_unmanaged=allow_unmanaged
        )
        org = plan.state["organization"]
        target = (org.get("alias") or org.get("name") or org["id"]) + "/" + options.name
        host = args.state.directory_target if kc else args.state.provider_target
        extra = {
            "warnings": warnings + plan.warnings,
            "context": host.context if host else None,
            "namespace": host.namespace if host else None,
        }
        if kc:
            extra["keycloak_url"] = kc.base
        if removing:
            extra["confirmation_target"] = target
        summary = {"status": "preview", **plan.summary(), **extra}
        event("plan", summary=summary)

        def apply_changes() -> dict[str, Any]:
            result = (
                remove_subscription(provider, options, allow_unmanaged=allow_unmanaged)
                if removing
                else apply_subscription(provider, options)
            )
            return {**result, **extra}

        def replay_fields(execute: bool) -> list[str]:
            return replay_arguments(args, options, apply=execute)

        run_mutation(
            args,
            summary,
            apply=apply_changes,
            replay_arguments=replay_fields,
            render=show,
            resource="subscription",
            name=(plan.state.get("existing") or {}).get("id") or options.name,
            result_name=lambda result: str(
                result.get("subscription_id") or result.get("subscription") or options.name
            ),
            existed=plan.state.get("existing") is not None,
            changed=bool(plan.actions),
            reader=ask,
            confirmation=Confirmation("subscription", target, args.confirm_subscription)
            if removing
            else None,
            target={"provider_url": provider.base, "organization_id": org["id"]},
        )
