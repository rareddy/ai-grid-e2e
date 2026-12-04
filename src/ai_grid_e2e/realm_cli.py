"""Company-directory command arguments and execution."""

import argparse
import os
import sys
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.broker_secrets import BrokerSecret, open_broker_secret, secret_name
from ai_grid_e2e.cli_support import ask as ask
from ai_grid_e2e.cli_support import prompt as prompt
from ai_grid_e2e.cli_support import show as show
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.directory_cli import credentials as credentials
from ai_grid_e2e.directory_cli import directory_overrides as directory_overrides
from ai_grid_e2e.directory_cli import keycloak_connection as keycloak_connection
from ai_grid_e2e.directory_cli import resolve_target as resolve_target
from ai_grid_e2e.environment import Environment
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.group_picker import select_groups
from ai_grid_e2e.keycloak.company import (
    DEFAULT_GROUPS,
    CompanyPlan,
    apply_company_realm,
    plan_company_realm,
    plan_company_removal,
    remove_company_realm,
)
from ai_grid_e2e.keycloak.groups import (
    GroupOptions,
    GroupPlan,
    apply_group,
    plan_group,
    remove_group,
)
from ai_grid_e2e.keycloak.inventory import require_realm
from ai_grid_e2e.keycloak.realm import RealmOptions
from ai_grid_e2e.keycloak.transport import Keycloak
from ai_grid_e2e.keycloak.users import (
    UserOptions,
    UserPlan,
    apply_user,
    discover_user_groups,
    find_user,
    plan_user,
    plan_user_removal,
    remove_user,
)
from ai_grid_e2e.mutations import Confirmation, run_mutation
from ai_grid_e2e.organization_cli import organization_arguments
from ai_grid_e2e.secret_prompt import read_secret


def replay_arguments(
    args: argparse.Namespace,
    options: RealmOptions | UserOptions | GroupOptions,
    *,
    apply: bool,
) -> list[str]:
    args = invocation(args)
    result = [
        args.verb,
        args.kind,
        options.username if isinstance(options, UserOptions) else options.name,
        *args.replay_flags("directory"),
        "--shared-realm",
        options.shared_realm,
        "--apply" if apply else "--dry-run",
    ]
    if isinstance(options, GroupOptions):
        result += ["--realm", options.realm]
        if args.verb == "remove" and args.allow_unmanaged:
            result += ["--allow-unmanaged"]
        return result
    if isinstance(options, UserOptions):
        result += ["--realm", options.realm]
        if args.verb == "create":
            for flag in ("email", "first_name", "last_name", "organization_alias"):
                value = getattr(options, flag)
                if value is not None:
                    result += ["--" + flag.replace("_", "-"), value]
            for group in options.groups:
                result += ["--group", group]
            for role in options.roles:
                result += ["--role", role]
            if not options.groups:
                result += ["--no-groups"]
            for flag in ("permanent_password", "verify_test_email"):
                if getattr(options, flag):
                    result += ["--" + flag.replace("_", "-")]
            result += ["--password-env", args.password_env]
        elif args.allow_unmanaged:
            result += ["--allow-unmanaged"]
        return result
    if args.verb == "remove" and args.allow_unmanaged:
        result += ["--allow-unmanaged"]
    if args.verb == "create":
        groups = realm_groups(args)
        result += [arg for name in groups for arg in ("--group", name)] or ["--no-groups"]
    if args.secret_name:
        result += ["--secret-name", args.secret_name]
    if args.idp_file:
        result += ["--idp-file", str(args.idp_file)]
    return result


def realm_arguments(
    realm: argparse.ArgumentParser,
    *,
    creating: bool,
    kind: str = "realm",
    reading: bool = False,
    patching: bool = False,
) -> None:
    realm.add_argument(
        "name",
        nargs="?",
        help={
            "user": "Username",
            "group": "Group name/path",
            "realm": "Company realm name",
            "subscription": "Subscription name",
            "organization": "Organization alias (create) or exact name/alias/ID (remove)",
        }[kind],
    )
    add_common_arguments(realm, "interactive")
    if not reading:
        writes = realm.add_mutually_exclusive_group()
        writes.add_argument("--apply", action="store_true", help="Execute the previewed changes")
        writes.add_argument(
            "--dry-run", action="store_true", help="Preview only, even interactively"
        )
    add_common_arguments(
        realm,
        "context",
        "environment",
        "environment_context",
        "kubeconfig",
        "cluster",
        "namespace",
        "route",
        "deployment",
        "url",
        "ca_file",
        "shared_realm",
    )
    if kind == "subscription":
        subscription_arguments(realm, creating=creating)
    elif kind == "organization":
        organization_arguments(realm, creating=creating)
    elif kind == "group":
        realm.set_defaults(app_client=None)
        realm.add_argument("--realm", help="Company realm containing the group")
        if not creating and not reading and not patching:
            realm.add_argument(
                "--confirm-group", metavar="REALM/GROUP", help="Exact deletion target for CI"
            )
            realm.add_argument(
                "--allow-unmanaged",
                action="store_true",
                help="Allow deletion of an empty group without a utility ownership marker",
            )
    elif kind == "user":
        realm.set_defaults(app_client=None)
        realm.add_argument("--realm", help="Realm containing the user")
        if creating:
            for flag in ("email", "first-name", "last-name"):
                realm.add_argument("--" + flag)
            groups = realm.add_mutually_exclusive_group()
            groups.add_argument(
                "--group",
                action="append",
                metavar="NAME",
                help="AI Grid Tenant User group name/path; repeat for each group",
            )
            groups.add_argument(
                "--no-groups", action="store_true", help="Skip AI Grid Tenant User group selection"
            )
            realm.add_argument(
                "--role",
                action="append",
                choices=("users", "admins"),
                help="Organization role, separate from groups; defaults to users",
            )
            realm.add_argument(
                "--organization-alias",
                help="Legacy organization/IdP selector; ignored for native realm-local grants",
            )
            realm.add_argument(
                "--password-env",
                default="AI_GRID_USER_PASSWORD",
                help="Environment variable holding a new user's initial password",
            )
            realm.add_argument(
                "--permanent-password",
                action="store_true",
                default=True,
                help="Compatibility flag; new user passwords are always permanent",
            )
            realm.add_argument(
                "--verify-test-email",
                action="store_true",
                help="Compatibility flag; supplied user emails are verified by default",
            )
        elif not reading and not patching:
            realm.add_argument(
                "--confirm-user",
                metavar="REALM/USERNAME",
                help="Explicit user deletion confirmation for CI",
            )
            realm.add_argument(
                "--allow-unmanaged",
                action="store_true",
                help="Allow removal of an existing user without a utility ownership marker",
            )
    else:
        if not reading and not patching:
            realm.add_argument(
                "--secret-name",
                help="CPA broker Secret on the hub; default REALM-broker"
                + ("" if creating else " (removed only if this realm created it)"),
            )
            if creating:
                realm.add_argument(
                    "--group",
                    action="append",
                    metavar="NAME",
                    help="Directory group to create; repeat. Replaces the default admins and users",
                )
                realm.add_argument(
                    "--no-groups",
                    action="store_true",
                    help="Create no directory groups",
                )
            realm.add_argument(
                "--idp-file",
                type=Path,
                help="Organization IdP config for ag create organization --idp-config-file; "
                "default idp/REALM.json beside the environment file"
                + ("" if creating else " (removed only if unchanged)"),
            )
        if not creating and not reading and not patching:
            realm.add_argument(
                "--confirm-realm",
                metavar="NAME",
                help="Explicit deletion confirmation for CI; must exactly match the realm name",
            )
            realm.add_argument(
                "--allow-unmanaged",
                action="store_true",
                help="Delete a reviewed untracked realm; preserves organizations/IdPs",
            )
        realm.set_defaults(
            organization_alias=None,
            app_client=None,
            display_name=None,
            idp_alias=None,
            domain=None,
            trust_email=None,
        )
    add_common_arguments(
        realm,
        "admin_secret",
        "token_env",
        "client_id",
        "client_secret_env",
        "admin_user_env",
        "admin_password_env",
        "auth_realm",
        "output",
    )


def subscription_arguments(command: argparse.ArgumentParser, *, creating: bool) -> None:
    command.set_defaults(app_client=None)
    command.add_argument(
        "--organization",
        help="Exact organization name, alias, or ID; collected first interactively",
    )
    command.add_argument(
        "--realm", help="Disambiguate the linked company realm for --groups-from-keycloak"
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


def collect(args: argparse.Namespace) -> RealmOptions:
    args = invocation(args)
    if not args.name:
        if not args.interactive:
            raise AgError("Provide a realm NAME or use --interactive.")
        args = args.with_options(name=prompt("Company realm name"))
    options = RealmOptions(
        args.name,
        shared_realm=args.shared_realm or "saas",
        app_client=args.app_client or "tenant-demo",
        organization_alias=args.organization_alias if args.verb == "create" else None,
        display_name=args.display_name,
        idp_alias=args.idp_alias,
        domain=args.domain,
        trust_email=args.trust_email,
    )
    options.validate()
    return options


def realm_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    with ExitStack() as stack:
        resolve_target(args, stack)
        options = collect(args)
        execute_realm(args, options)


def user_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    with ExitStack() as stack:
        resolve_target(args, stack)
        if not args.name:
            if not args.interactive:
                raise AgError("Provide a username or use --interactive.")
            args = args.with_options(name=prompt("Username"))
        if not args.realm:
            if not args.interactive:
                raise AgError("Provide --realm or use --interactive.")
            args = args.with_options(realm=prompt("Company realm"))
        options = UserOptions(args.realm, args.name, shared_realm=args.shared_realm)
        options.validate()
        with keycloak_connection(args) as (kc, warnings):
            require_realm(kc, args.realm)
            if args.verb == "create":
                if args.interactive:
                    if not find_user(kc, args.realm, args.name):
                        for flag, label in (
                            ("email", "Email"),
                            ("first_name", "First name"),
                            ("last_name", "Last name"),
                        ):
                            if getattr(args, flag) is None:
                                args = args.with_options(
                                    **{flag: ask(label + " (optional): ").strip() or None}
                                )
                    if args.group is None and not args.no_groups:
                        discovery_options = replace(
                            options, organization_alias=args.organization_alias
                        )
                        args = args.with_options(
                            group=list(
                                select_groups(
                                    list(discover_user_groups(kc, discovery_options)), ask
                                )
                            )
                        )
                options = replace(
                    options,
                    email=args.email,
                    first_name=args.first_name,
                    last_name=args.last_name,
                    groups=tuple(args.group or []),
                    verify_test_email=args.verify_test_email,
                    permanent_password=args.permanent_password,
                    organization_alias=args.organization_alias,
                    roles=tuple(args.role or []),
                )
            execute_options(kc, args, options, warnings)


def group_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    with ExitStack() as stack:
        resolve_target(args, stack)
        if not args.name:
            if not args.interactive:
                raise AgError("Provide a group NAME or use --interactive.")
            args = args.with_options(name=prompt("Group name/path"))
        if not args.realm:
            if not args.interactive:
                raise AgError("Provide --realm or use --interactive.")
            args = args.with_options(realm=prompt("Company realm"))
        options = GroupOptions(args.realm, args.name, args.shared_realm)
        options.validate()
        with keycloak_connection(args) as (kc, warnings):
            require_realm(kc, args.realm)
            execute_options(kc, args, options, warnings)


def user_password(args: argparse.Namespace) -> str:
    args = invocation(args)
    value = os.environ.get(args.password_env)
    if value:
        return value
    if not args.interactive or not sys.stdin.isatty():
        raise AgError(f"Set {args.password_env} for the new user's initial password.")
    value = read_secret("New user password: ")
    if not value or value != read_secret("Repeat new user password: "):
        raise AgError("New user passwords must be nonempty and match.")
    return value


def realm_groups(args: argparse.Namespace) -> tuple[str, ...]:
    """``--group`` names, none with ``--no-groups``, else the default admins and users."""
    args = invocation(args)
    if args.no_groups and args.group:
        raise AgError("Use --group or --no-groups, not both.")
    if args.no_groups:
        return ()
    return tuple(dict.fromkeys(args.group)) if args.group else DEFAULT_GROUPS


def default_idp_file(environment: Environment | None, realm: str) -> Path:
    """``idp/REALM.json`` beside the environment file (default ``.config``)."""
    root = environment.source.parent if environment and environment.source else Path(".config")
    return root / "idp" / (realm + ".json")


def execute_realm(args: argparse.Namespace, options: RealmOptions) -> None:
    args = invocation(args)
    name = secret_name(options.name, args.secret_name)
    environment = args.state.environment
    idp_file = args.idp_file or default_idp_file(environment, options.name)
    args = args.with_options(secret_name=name, idp_file=idp_file.expanduser().absolute())
    with ExitStack() as stack:
        kc, warnings = stack.enter_context(keycloak_connection(args))
        hub = stack.enter_context(open_broker_secret(args.state.environment, name))
        execute_options(kc, args, options, warnings, broker_secret=hub)


def existed(plan: Any) -> bool:
    """Whether a create repairs an existing directory object rather than creating it."""
    if isinstance(plan, CompanyPlan):
        return bool(getattr(plan.remote, "state", {}).get("realm"))
    return bool(plan.state.get("user") or plan.state.get("group"))


def execute_options(
    kc: Keycloak,
    args: argparse.Namespace,
    options: RealmOptions | UserOptions | GroupOptions,
    warnings: list[str],
    *,
    broker_secret: BrokerSecret | None = None,
) -> None:
    args = invocation(args)
    removing = args.verb == "remove"
    plan: CompanyPlan | UserPlan | GroupPlan
    if isinstance(options, GroupOptions):
        plan = plan_group(
            kc, options, removing=removing, allow_unmanaged=getattr(args, "allow_unmanaged", False)
        )
    elif isinstance(options, UserOptions):
        plan = (
            plan_user_removal(kc, options, allow_unmanaged=args.allow_unmanaged)
            if removing
            else plan_user(kc, options)
        )
    else:
        plan = (
            plan_company_removal(
                kc,
                options.name,
                options.shared_realm,
                allow_unmanaged=args.allow_unmanaged,
                broker_secret=broker_secret,
                idp_file=args.idp_file,
            )
            if removing
            else plan_company_realm(
                kc,
                options,
                broker_secret=broker_secret,
                idp_file=args.idp_file,
                groups=realm_groups(args),
            )
        )
    directory = args.state.directory_target
    extra = {
        "warnings": warnings + plan.summary().get("warnings", []),
        "context": directory.context if directory else args.options.get("context"),
        "namespace": directory.namespace if directory else args.options.get("namespace"),
    }
    event("plan", summary={**plan.summary(), **extra})

    def apply_changes() -> dict[str, Any]:
        if isinstance(options, GroupOptions):
            result = (
                remove_group(kc, options, allow_unmanaged=args.allow_unmanaged)
                if removing
                else apply_group(kc, options)
            )
        elif isinstance(options, UserOptions):
            if removing:
                result = remove_user(kc, options, allow_unmanaged=args.allow_unmanaged)
            else:
                password = (
                    user_password(args)
                    if not find_user(kc, options.realm, options.username)
                    else None
                )
                result = apply_user(kc, options, password=password)
        else:
            result = (
                remove_company_realm(
                    kc,
                    options.name,
                    options.shared_realm,
                    allow_unmanaged=args.allow_unmanaged,
                    broker_secret=broker_secret,
                    idp_file=args.idp_file,
                )
                if removing
                else apply_company_realm(
                    kc,
                    options,
                    broker_secret=broker_secret,
                    idp_file=args.idp_file,
                    groups=realm_groups(args),
                )
            )
        return {**result, **extra}

    target = (
        options.realm + "/" + options.username
        if isinstance(options, UserOptions)
        else options.realm + "/" + options.name
        if isinstance(options, GroupOptions)
        else options.name
    )
    run_mutation(
        args,
        {"status": "preview", **plan.summary(), **extra},
        apply=apply_changes,
        replay_arguments=lambda execute: replay_arguments(args, options, apply=execute),
        render=show,
        resource=args.kind,
        name=options.username if isinstance(options, UserOptions) else options.name,
        existed=existed(plan),
        reader=ask,
        changed=bool(plan.actions),
        confirmation=Confirmation(args.kind, target, getattr(args, "confirm_" + args.kind))
        if removing
        else None,
        target={"keycloak_url": kc.base, **extra},
    )
