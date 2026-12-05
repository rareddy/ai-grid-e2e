"""Kubectl-style entry point for AI Grid utilities."""

import argparse
import copy
import io
import os
import sys
import traceback
from contextlib import redirect_stderr
from pathlib import Path

from ai_grid_e2e import command_handlers
from ai_grid_e2e.api_key_cli import api_key_arguments
from ai_grid_e2e.audit import (
    Audit,
    AuditError,
    active,
    event,
    replay,
    safe_argv,
)
from ai_grid_e2e.catalog_cli import catalog_arguments
from ai_grid_e2e.cli_audit import AuditParser, register_parser_factory
from ai_grid_e2e.cli_support import ask as ask
from ai_grid_e2e.cli_support import error_message, require_interactive
from ai_grid_e2e.cli_support import prompt as prompt
from ai_grid_e2e.cli_support import show as show
from ai_grid_e2e.command_context import command_context, invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.directory_cli import DIRECTORY_ERROR_FLAGS
from ai_grid_e2e.directory_cli import credentials as credentials
from ai_grid_e2e.directory_cli import directory_overrides as directory_overrides
from ai_grid_e2e.directory_cli import keycloak_connection as keycloak_connection
from ai_grid_e2e.directory_cli import resolve_target as resolve_target
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.model_cli import model_arguments
from ai_grid_e2e.organization_cli import organization_arguments
from ai_grid_e2e.policy import active as protection_policy
from ai_grid_e2e.query_cli import query_arguments
from ai_grid_e2e.realm_cli import collect as collect
from ai_grid_e2e.realm_cli import execute_options as execute_options
from ai_grid_e2e.realm_cli import execute_realm as execute_realm
from ai_grid_e2e.realm_cli import group_command as group_command
from ai_grid_e2e.realm_cli import realm_arguments as realm_arguments
from ai_grid_e2e.realm_cli import realm_command as realm_command
from ai_grid_e2e.realm_cli import replay_arguments as replay_arguments
from ai_grid_e2e.realm_cli import subscription_arguments as subscription_arguments
from ai_grid_e2e.realm_cli import user_command as user_command
from ai_grid_e2e.realm_cli import user_password as user_password
from ai_grid_e2e.resource_cli import patch_arguments, provider_arguments
from ai_grid_e2e.resource_files import add_arguments, document_arguments
from ai_grid_e2e.session_cli import session_arguments
from ai_grid_e2e.tenant_model_cli import model_list_arguments
from ai_grid_e2e.tenant_subscription_cli import subscription_list_arguments
from ai_grid_e2e.usage_cli import usage_arguments


def parser() -> argparse.ArgumentParser:
    root = AuditParser(prog="ag", description=__doc__)
    verbs = root.add_subparsers(dest="verb", required=True)
    for verb, description in (("create", "Create resources"), ("remove", "Remove owned resources")):
        command = verbs.add_parser(verb, help=description)
        kinds = command.add_subparsers(dest="kind", required=True)
        realm = kinds.add_parser("realm", help=f"{description} for a Keycloak company realm")
        realm_arguments(realm, creating=verb == "create")
        user = kinds.add_parser("user", help=f"{description} for a user in a given realm")
        realm_arguments(user, creating=verb == "create", kind="user")
        group = kinds.add_parser("group", help=f"{description} for a group in a company realm")
        realm_arguments(group, creating=verb == "create", kind="group")
        subscription = kinds.add_parser(
            "subscription", help=f"{description} for an organization's subscription"
        )
        realm_arguments(subscription, creating=verb == "create", kind="subscription")
        organization = kinds.add_parser(
            "organization", help="Manage an organization separately from its identity realm"
        )

        organization_arguments(organization, creating=verb == "create")

        api_key_arguments(
            kinds.add_parser("api-key", help="Manage a key as a signed-in tenant user"),
            creating=verb == "create",
        )
    session_arguments(verbs.add_parser("login", help="Sign in as a tenant user"), login=True)
    session_arguments(
        verbs.add_parser("logout", help="Close managed browser sessions"), logout=True
    )

    get = verbs.add_parser("get", aliases=["list"], help="Read tenant or provider resources")
    resources = get.add_subparsers(dest="kind", required=True)

    usage_arguments(
        resources.add_parser("usage", help="Read provider usage-log metrics or records")
    )
    models = resources.add_parser(
        "models", aliases=["model"], help="List models in the selected scope"
    )
    models.set_defaults(kind="tenant-models", resource="model")
    model_list_arguments(models)
    subscriptions = resources.add_parser(
        "subscriptions", aliases=["subscription"], help="List subscriptions in the selected scope"
    )
    subscriptions.set_defaults(kind="tenant-subscriptions", resource="subscription")
    subscription_list_arguments(subscriptions)

    catalog_arguments(models)
    catalog_arguments(subscriptions)
    organizations = resources.add_parser(
        "organizations", aliases=["organization"], help="List organizations as cloud provider admin"
    )
    organizations.set_defaults(kind="provider-organizations", resource="organization")

    provider_arguments(organizations)
    next(
        a for a in organizations._actions if a.dest == "name"
    ).help = "Optional exact organization name or UUID"
    session_arguments(resources.add_parser("sessions", help="List managed browser identities"))

    keys = resources.add_parser(
        "api-keys", aliases=["api-key"], help="List API keys as the signed-in user"
    )
    model_list_arguments(keys)
    keys.set_defaults(kind="key-catalog")
    clusters = resources.add_parser(
        "clusters", aliases=["cluster"], help="Provider cluster inventory"
    )
    provider_arguments(clusters)
    clusters.add_argument(
        "--type",
        dest="cluster_type",
        choices=("ingress", "inference", "combined"),
        help="Filter by cluster type; combined selects clusters serving both roles",
    )
    clusters.set_defaults(kind="provider-clusters", resource="cluster")
    for resource in ("realm", "user", "group"):
        read = resources.add_parser(resource + "s", aliases=[resource])
        realm_arguments(read, creating=False, kind=resource, reading=True)
        read.set_defaults(kind="directory-read", resource=resource)
    patch = verbs.add_parser("patch", help="Update an existing resource using JSON merge patch")
    patches = patch.add_subparsers(dest="kind", required=True)
    for resource in ("model", "subscription", "organization", "cluster"):
        command = patches.add_parser(resource)
        patch_arguments(command, cluster=resource == "cluster")
        command.set_defaults(kind="provider-patch", resource=resource)
    user_patch = patches.add_parser(
        "user", help="Update enabled state, group memberships or broker roles"
    )
    realm_arguments(user_patch, creating=False, kind="user", patching=True)
    source = user_patch.add_mutually_exclusive_group(required=True)
    patch_action = source.add_argument("--patch", "-p")
    patch_action.audit_policy = "omit"  # type: ignore[attr-defined]
    source.add_argument("--patch-file", type=Path)
    user_patch.add_argument("--type", choices=("merge",), default="merge")
    user_patch.set_defaults(kind="directory-patch", resource="user")
    query_arguments(verbs.add_parser("query", help="Run OpenAI chat inference using an API key"))

    deploy = verbs.add_parser("deploy", help="Deploy workloads")
    deployments = deploy.add_subparsers(dest="kind", required=True)
    model_arguments(deployments.add_parser("model", help="Deploy a model through the provider"))
    undeploy = verbs.add_parser("undeploy", help="Undeploy workloads")
    removals = undeploy.add_subparsers(dest="kind", required=True)
    model_arguments(
        removals.add_parser("model", help="Undeploy a model through the provider"),
        undeploying=True,
    )
    # kubectl behavior: removing a missing target is NotFound unless explicitly ignored.
    for verb in ("remove", "undeploy"):
        for removal in subcommands(verbs.choices[verb]).values():
            add_common_arguments(removal, "ignore_not_found")
    # Separate read trees so exact get can select a document while list stays flag-only.
    verbs.choices["list"] = copy.deepcopy(verbs.choices["get"])

    add_arguments(root)
    return root


def subcommands(command: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in command._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def dispatch(args: argparse.Namespace, argv: list[str]) -> int:
    args = invocation(args)
    try:
        require_interactive(args)
        if args.kind in (
            "provider-clusters",
            "directory-read",
            "key-catalog",
            "inference",
            "provider-usage",
        ):
            event(
                "execution",
                apply=getattr(args, "apply", False) and not getattr(args, "dry_run", False),
                **replay(argv, omit_confirmations=True),
            )
        command_handlers.invoke(args)
    except AgError as error:
        command_context(args).command_error = error
        event("error", **error.as_dict())
        print(f"Error: {error_message(error, extra_flags=DIRECTORY_ERROR_FLAGS)}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        event("cancelled")
        print("Cancelled.", file=sys.stderr)
        return 130
    except AuditError:
        raise
    except Exception as error:
        frames = traceback.extract_tb(error.__traceback__)
        last = frames[-1] if frames else None
        event(
            "error",
            message="Unexpected internal error",
            exception_type=type(error).__name__,
            module=Path(last.filename).stem if last else None,
            function=last.name if last else None,
        )
        command_context(args).command_error = AgError(
            "Unexpected internal error; inspect diagnostics or use --debug."
        )
        print(
            "Error: unexpected internal error; use --debug or AG_DEBUG=1 for sanitized frames.",
            file=sys.stderr,
        )
        if getattr(args, "debug", False) or os.environ.get("AG_DEBUG") == "1":
            # Frame locations are useful; exception strings and locals may contain secrets.
            for frame in frames:
                print(
                    f"  {Path(frame.filename).name}:{frame.lineno} in {frame.name}", file=sys.stderr
                )
            print(type(error).__name__, file=sys.stderr)
        return 1
    return 0


def run(argv: list[str]) -> int:

    try:
        root = parser()
        resolved = document_arguments(root, argv)
        if resolved != argv:
            # A malformed document must not echo its values in argparse diagnostics.
            with redirect_stderr(io.StringIO()):
                try:
                    args = root.parse_args(resolved)
                except SystemExit:
                    raise AgError(
                        "Resource document/options do not match this command; see its help."
                    ) from None
        else:
            try:
                args = root.parse_args(argv)
            except SystemExit as error:
                # argparse exits 2 for usage errors; kubectl exits 1 for every error.
                if error.code == 2:
                    raise SystemExit(1) from None
                raise
        return dispatch(args, argv)
    except AgError as error:
        event("error", **error.as_dict())
        print(f"Error: {error_message(error, extra_flags=DIRECTORY_ERROR_FLAGS)}", file=sys.stderr)
        return 1


def complete() -> None:
    """Shell tab completion (argcomplete); exits before any audit or command work."""
    import argcomplete

    argcomplete.autocomplete(parser())


def main(argv: list[str] | None = None) -> int:
    if argv is None and "_ARGCOMPLETE" in os.environ:
        complete()
    raw = list(argv) if argv is not None else sys.argv[1:]

    policy_token = protection_policy.set({})
    audit = None
    token = None
    code = 1
    try:
        audit = Audit()
        token = active.set(audit)
        audit.record("command_start", argv=safe_argv(raw), cwd=str(Path.cwd()))
        try:
            code = run(raw)
        except SystemExit as error:
            code = error.code if isinstance(error.code, int) else 1
            raise
        finally:
            audit.record("command_end", exit_code=code)
        return code
    except AuditError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    finally:
        protection_policy.reset(policy_token)
        if token is not None:
            active.reset(token)
        if audit is not None:
            audit.close()


register_parser_factory(parser)


if __name__ == "__main__":
    sys.exit(main())
