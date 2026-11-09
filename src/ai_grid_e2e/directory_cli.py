"""Realm-local inventory and native user grants using explicit Keycloak credentials."""

import argparse
import getpass
import hashlib
import json
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.cli_support import prompt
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
from ai_grid_e2e.keycloak.groups import group_definitions
from ai_grid_e2e.keycloak.realm import realm_path
from ai_grid_e2e.keycloak.roles import client_roles
from ai_grid_e2e.keycloak.target import Target
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.keycloak.users import UserOptions, find_user
from ai_grid_e2e.mutations import run_mutation
from ai_grid_e2e.policy import is_protected
from ai_grid_e2e.rendering import render


def patch_user(
    kc: Keycloak, realm: str, name: str, patch: Any, *, apply: bool, shared_realm: str = "saas"
) -> dict[str, Any]:
    UserOptions(realm, name, shared_realm=shared_realm).validate()
    if is_protected("realm", realm, extra=(shared_realm,)):
        raise AgError("Shared/administration realms are protected from user patches.")
    if not isinstance(patch, dict) or not patch or set(patch) - {"enabled", "groups", "roles"}:
        raise AgError("User patch supports enabled, groups and roles only.")
    if "enabled" in patch and type(patch["enabled"]) is not bool:
        raise AgError("enabled must be true or false.")
    for field in ("groups", "roles"):
        if field in patch and (
            not isinstance(patch[field], list)
            or any(not isinstance(v, str) for v in patch[field])
            or len(set(patch[field])) != len(patch[field])
        ):
            raise AgError(f"{field} must be a list of distinct names.")
    root = realm_path(realm)
    user = find_user(kc, realm, name)
    if not user:
        raise AgError("User was not found in the selected realm.")
    path = root + "/users/" + enc(user["id"])
    current = kc.api(path)
    memberships = kc.all(path + "/groups") if "groups" in patch else []
    definitions = group_definitions(kc, realm) if "groups" in patch else {}
    if any(g not in definitions for g in patch.get("groups", [])):
        raise AgError("Unknown group path; list realm groups first.")
    role_path = ""
    existing_roles: list[dict[str, Any]] = []
    definitions_roles: dict[str, dict[str, Any]] = {}
    if "roles" in patch:
        if set(patch["roles"]) - {"users", "admins"}:
            raise AgError("Organization roles must be users or admins.")
        brokers = kc.api(root + "/clients?clientId=saas-broker")
        if len(brokers) != 1:
            raise AgError("Expected one saas-broker client in the company realm.")
        definitions_roles = client_roles(kc, root, brokers[0])
        if any(r not in definitions_roles for r in patch["roles"]):
            raise AgError("Broker role definition is missing.")
        role_path = path + "/role-mappings/clients/" + enc(brokers[0]["id"])
        existing_roles = kc.api(role_path)
    summary = {"realm": realm, "user": name, "fields": sorted(patch), "status": "preview"}
    if not apply:
        return summary
    # Keycloak offers no version lock. Detect changes since planning before the first write.
    if kc.api(path) != current:
        raise AgError("User changed during planning; retry.")
    if "groups" in patch and kc.all(path + "/groups") != memberships:
        raise AgError("Memberships changed during planning; retry.")
    if role_path and kc.api(role_path) != existing_roles:
        raise AgError("Roles changed during planning; retry.")
    if "enabled" in patch and current.get("enabled") != patch["enabled"]:
        kc.api(path, "PUT", {**current, "enabled": patch["enabled"]})
    if "groups" in patch:
        desired = {definitions[g]["id"] for g in patch["groups"]}
        old = {g["id"] for g in memberships}
        for group_id in sorted(desired - old):
            kc.api(path + "/groups/" + enc(group_id), "PUT")
        for group_id in sorted(old - desired):
            kc.api(path + "/groups/" + enc(group_id), "DELETE")
        if {g["id"] for g in kc.all(path + "/groups")} != desired:
            raise AgError("Group readback differs; inspect before retrying.")
    if role_path:
        old_roles = {r["name"]: r for r in existing_roles if r["name"] in ("users", "admins")}
        desired_roles = set(patch["roles"])
        removed = [v for k, v in old_roles.items() if k not in desired_roles]
        added = [definitions_roles[r] for r in desired_roles - old_roles.keys()]
        if removed:
            kc.api(role_path, "DELETE", removed)
        if added:
            kc.api(role_path, "POST", added)
        if {
            r["name"] for r in kc.api(role_path) if r["name"] in ("users", "admins")
        } != desired_roles:
            raise AgError("Role readback differs; inspect before retrying.")
    if "enabled" in patch and kc.api(path).get("enabled") != patch["enabled"]:
        raise AgError("User enabled-state readback differs.")
    return {**summary, "status": "saved", "note": "Existing tokens/keys may remain valid."}


def directory_command(args: argparse.Namespace) -> None:

    args = invocation(args)
    with ExitStack() as stack:
        resolve_target(args, stack)
        with keycloak_connection(args) as (kc, _warnings):
            if args.resource != "realm" and not args.realm:
                if args.interactive:
                    args = args.with_options(realm=input("Company realm: ").strip())
                if not args.realm:
                    raise AgError("Provide --realm.")
            if args.kind == "directory-patch":
                if not args.name:
                    raise AgError("Provide the username.")
                try:
                    raw = args.patch_file.read_text() if args.patch_file else args.patch
                    patch = json.loads(raw)
                except (OSError, ValueError):
                    raise AgError("Cannot read valid JSON patch.") from None
                result = patch_user(
                    kc, args.realm, args.name, patch, apply=False, shared_realm=args.shared_realm
                )
                run_mutation(
                    args,
                    result,
                    apply=lambda: patch_user(
                        kc, args.realm, args.name, patch, apply=True, shared_realm=args.shared_realm
                    ),
                    replay_arguments=lambda execute: [
                        "patch",
                        "user",
                        args.name,
                        "--realm",
                        args.realm,
                        *args.replay_flags("directory"),
                        *(
                            ["--patch-file", str(args.patch_file)]
                            if args.patch_file
                            else ["--patch", args.patch]
                        ),
                        "--apply" if execute else "--dry-run",
                    ],
                    render=lambda value, output: render(value, output),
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
            fields: tuple[str, ...]
            if args.resource == "realm":
                items = kc.api("/admin/realms")
                if args.name:
                    items = [i for i in items if i.get("realm") == args.name]
                fields = ("id", "realm", "displayName", "enabled")
            elif args.resource == "user":
                if args.name:
                    user = find_user(kc, args.realm, args.name)
                    items = [user] if user else []
                else:
                    items = kc.all(realm_path(args.realm) + "/users")
                fields = (
                    "id",
                    "username",
                    "email",
                    "emailVerified",
                    "enabled",
                    "firstName",
                    "lastName",
                    "groups",
                    "roles",
                )
                if args.name and items:
                    path = realm_path(args.realm) + "/users/" + enc(items[0]["id"])
                    items[0]["groups"] = [
                        g.get("path") or g["name"] for g in kc.all(path + "/groups")
                    ]
                    brokers = kc.api(realm_path(args.realm) + "/clients?clientId=saas-broker")
                    if len(brokers) == 1:
                        items[0]["roles"] = [
                            r["name"]
                            for r in kc.api(
                                path + "/role-mappings/clients/" + enc(brokers[0]["id"])
                            )
                        ]
            else:
                groups = group_definitions(kc, args.realm)
                items = [
                    {**g, "path": p}
                    for p, g in groups.items()
                    if args.name is None or args.name in (p, g["id"])
                ]
                fields = ("id", "name", "path")
            if args.name and len(items) != 1:
                raise AgError("Resource was not found or was ambiguous.")
            render([{k: i[k] for k in fields if k in i} for i in items], args.output)


def directory_overrides(args: argparse.Namespace) -> DirectoryOverrides:
    """Translate CLI selections once; the directory library does not depend on argparse."""
    args = invocation(args)
    return DirectoryOverrides(
        **{
            name: getattr(args, name)
            for name in DirectoryOverrides.__dataclass_fields__
            if getattr(args, name, None) is not None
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
    password = getpass.getpass("Keycloak administrator password (hidden): ")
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
