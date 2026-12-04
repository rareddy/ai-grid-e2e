"""Realm-local inventory and native user grants using explicit Keycloak credentials."""

import argparse
import hashlib
import json
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.cli_support import prompt, show_fields
from ai_grid_e2e.command_context import command_context, invocation
from ai_grid_e2e.configuration import load_environment
from ai_grid_e2e.directory_access import (
    DirectoryCredentialsRequired,
    DirectoryOverrides,
    DirectorySelectionRequired,
    DirectoryTarget,
    directory_credentials,
    open_directory,
    resolve_directory,
)
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.inventory import (
    get_group,
    get_realm,
    get_user,
    list_groups,
    list_realms,
    list_users,
    require_realm,
)
from ai_grid_e2e.keycloak.target import Target
from ai_grid_e2e.keycloak.transport import Keycloak
from ai_grid_e2e.keycloak.users import UserOptions, apply_user_patch, plan_user_patch
from ai_grid_e2e.mutations import run_mutation
from ai_grid_e2e.rendering import Column, print_items
from ai_grid_e2e.secret_prompt import read_secret

DIRECTORY_ERROR_FLAGS = {
    "keycloak.url": "--url",
    "keycloak.target": "--context or --url",
    "keycloak.cluster": "--cluster",
    "keycloak.read-credentials": "--token-env or --client-id/--client-secret-env",
}


def directory_command(args: argparse.Namespace) -> None:

    args = invocation(args)
    with ExitStack() as stack:
        resolve_target(args, stack)
        with keycloak_connection(args) as (kc, _warnings):
            target = args.state.directory_target
            if target is None:
                raise AgError("Directory target was not resolved.")
            if args.resource != "realm" and not args.realm:
                if args.interactive:
                    args = args.with_options(realm=input("Company realm: ").strip())
                if not args.realm:
                    raise AgError("Provide --realm.")
            if args.resource != "realm":
                require_realm(kc, args.realm)
            if args.kind == "directory-patch":
                if not args.name:
                    raise AgError("Provide the username.")
                try:
                    raw = args.patch_file.read_text() if args.patch_file else args.patch
                    patch = json.loads(raw)
                except (OSError, ValueError):
                    raise AgError("Cannot read valid JSON patch.") from None
                plan = plan_user_patch(
                    kc, UserOptions(args.realm, args.name, shared_realm=target.shared_realm), patch
                )
                run_mutation(
                    args,
                    plan.summary(),
                    apply=lambda: apply_user_patch(kc, plan),
                    replay_arguments=lambda execute: [
                        "patch",
                        "user",
                        args.name,
                        "--realm",
                        args.realm,
                        *args.replay_flags("directory"),
                        "--shared-realm",
                        target.shared_realm,
                        *(
                            ["--patch-file", str(args.patch_file)]
                            if args.patch_file
                            else ["--patch", args.patch]
                        ),
                        "--apply" if execute else "--dry-run",
                    ],
                    render=show_fields,
                    resource="user",
                    name=args.name,
                    question="Apply user grants/state?",
                    before_apply=lambda: event(
                        "directory_patch",
                        realm=args.realm,
                        user=args.name,
                        fields=sorted(patch),
                        patch_sha256=hashlib.sha256(raw.encode()).hexdigest(),
                    ),
                )
                return
            items: list[dict[str, Any]]
            if args.resource == "realm":
                items = [get_realm(kc, args.name)] if args.name else list_realms(kc)
            elif args.resource == "user":
                items = (
                    [get_user(kc, args.realm, args.name)]
                    if args.name
                    else list_users(kc, args.realm)
                )
            else:
                items = (
                    [get_group(kc, args.realm, args.name)]
                    if args.name
                    else list_groups(kc, args.realm)
                )
            kind, columns, name = DIRECTORY_VIEWS[args.resource]
            print_items(items, args.output, kind=kind, columns=columns, name=name, exact=args.name)


DIRECTORY_VIEWS: dict[str, tuple[str, tuple[Column, ...], Callable[[dict[str, Any]], object]]] = {
    "realm": (
        "realm",
        (
            ("NAME", lambda item: item.get("realm")),
            ("ID", lambda item: item.get("id")),
            ("ENABLED", lambda item: item.get("enabled")),
            ("DISPLAY NAME", lambda item: item.get("displayName")),
        ),
        lambda item: item.get("realm"),
    ),
    "user": (
        "user",
        (
            ("USERNAME", lambda item: item.get("username")),
            ("ID", lambda item: item.get("id")),
            ("EMAIL", lambda item: item.get("email")),
            ("VERIFIED", lambda item: item.get("emailVerified")),
            ("ENABLED", lambda item: item.get("enabled")),
            ("GROUPS", lambda item: item.get("groups")),
        ),
        lambda item: item.get("username"),
    ),
    "group": (
        "group",
        (
            ("PATH", lambda item: item.get("path")),
            ("ID", lambda item: item.get("id")),
        ),
        lambda item: item.get("path"),
    ),
}


def directory_overrides(args: argparse.Namespace) -> DirectoryOverrides:
    """Translate CLI selections once; the directory library does not depend on argparse."""
    args = invocation(args)
    return DirectoryOverrides(
        **{
            name: args.options[name]
            for name in DirectoryOverrides.__dataclass_fields__
            if args.options.get(name) is not None
        }
    )


def credentials(args: argparse.Namespace) -> dict[str, Any]:
    args = invocation(args)
    target = command_context(args).directory_target or DirectoryTarget(
        **{k: v for k, v in vars(directory_overrides(args)).items() if v is not None}
    )
    try:
        return directory_credentials(target)
    except DirectoryCredentialsRequired:
        if not args.interactive:
            raise
    username = prompt("Keycloak administrator username", "admin")
    password = read_secret("Keycloak administrator password: ")
    if not password:
        raise AgError("Administrator password is required.")
    return {"username": username, "password": password}


def resolve_target(args: argparse.Namespace, stack: ExitStack) -> None:
    """CLI prompting adapter around the explicit directory resolver."""
    args = invocation(args)
    if args.state.directory_target is not None:
        return
    environment = load_environment(args)

    def choose(targets: list[Target]) -> Target:
        choices = {
            target.connection.name + "/" + target.namespace + "/" + target.route: target
            for target in targets
        }
        print("Keycloak deployments:\n" + "\n".join(choices), file=sys.stderr)
        selection = prompt("Select Keycloak deployment")
        if selection not in choices:
            raise AgError("Invalid Keycloak deployment selection.")
        return choices[selection]

    def missing(namespace: str | None, route: str | None) -> DirectoryOverrides:
        entered = prompt("Keycloak not found; enter its URL or hosting OpenShift context")
        if entered.startswith("https://"):
            return DirectoryOverrides(url=entered)
        return DirectoryOverrides(
            context=entered,
            namespace=prompt("Keycloak namespace", namespace or "maas-db"),
            route=prompt("Keycloak Route name", route or "keycloak"),
        )

    overrides = directory_overrides(args)
    try:
        target = resolve_directory(environment, overrides, stack)
    except DirectorySelectionRequired as error:
        if not args.interactive:
            raise
        if error.targets:
            selected = choose(error.targets)
            overrides = replace(
                overrides,
                cluster=None,
                context=selected.connection.context,
                url=selected.url,
                kubeconfig=selected.connection.kubeconfig,
                namespace=selected.namespace,
                route=selected.route,
            )
        else:
            entered = missing(overrides.namespace, overrides.route)
            overrides = replace(
                overrides,
                cluster=None,
                context=entered.context,
                url=entered.url,
                namespace=entered.namespace,
                route=entered.route,
            )
        target = resolve_directory(environment, overrides, stack)
    command_context(args).directory_target = target
    command_context(args).environment = environment


@contextmanager
def keycloak_connection(
    args: argparse.Namespace, *, read_only: bool = False
) -> Iterator[tuple[Keycloak, list[str]]]:
    args = invocation(args)
    with open_directory(
        command_context(args).environment,
        command_context(args).directory_target or directory_overrides(args),
        read_only=read_only,
        credential_loader=None if read_only else lambda _: credentials(args),
    ) as (kc, warnings):
        target = args.state.directory_target
        if target is not None:
            args.state.directory_target = replace(target, url=kc.base)
        yield kc, warnings
