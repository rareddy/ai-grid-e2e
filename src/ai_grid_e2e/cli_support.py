"""CLI prompts, mutation summaries, consent and resolved replay; no command imports."""

import argparse
import json
import sys
from collections.abc import Callable
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.command_context import command_context, invocation
from ai_grid_e2e.errors import AgError, ConfigError
from ai_grid_e2e.keycloak.groups import GroupOptions
from ai_grid_e2e.keycloak.realm import RealmOptions
from ai_grid_e2e.keycloak.users import UserOptions
from ai_grid_e2e.subscriptions import SubscriptionOptions


def error_message(error: AgError) -> str:
    """Add CLI spellings here while library errors identify configuration fields."""
    flags = {
        "provider.url": "--provider-url",
        "provider.cluster": "--cluster",
        "keycloak.url": "--url",
        "keycloak.target": "--context or --url",
        "keycloak.cluster": "--cluster",
        "keycloak.read-credentials": "--token-env or --client-id/--client-secret-env",
        "tenant.url": "--tenant-url",
        "tenant.login-origin": "--login-origin",
        "tenant.login-timeout": "--login-timeout",
    }
    flag = flags.get(error.field or "") if isinstance(error, ConfigError) else None
    return f"{error} ({flag})" if flag else str(error)


def ask(label: str) -> str:
    print(label, end="", file=sys.stderr, flush=True)
    return input()


def prompt(label: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    value = ask(label + suffix + ": ").strip()
    result = value or default
    if not result:
        raise AgError(f"{label} is required.")
    return result


def show(summary: dict[str, Any], output: str) -> None:
    event("summary", summary=summary)
    if output == "json":
        print(json.dumps(summary, indent=2))
        return
    if summary.get("identity_contract"):
        print("Identity contract: " + summary["identity_contract"])
    if "keycloak_url" in summary:
        print(f"Keycloak: {summary['keycloak_url']}")
        print(f"Realm: {summary['realm']}")
    if summary.get("model"):
        print(f"Provider: {summary['provider_url']}")
        print(f"Model: {summary['model']}")
        if summary.get("desired"):
            print("Desired configuration: " + json.dumps(summary["desired"], sort_keys=True))
        if summary.get("confirmation_target"):
            print("Deletion confirmation target: " + summary["confirmation_target"])
    if summary.get("group"):
        print(
            f"Group: {summary['group']} (ID: {summary.get('group_id') or 'assigned on creation'})"
        )
    if summary.get("subscription"):
        print(f"Provider: {summary['provider_url']}")
        print(f"Organization: {summary['organization']} ({summary['organization_id']})")
        print(f"Subscription: {summary['subscription']}")
        if summary.get("maas_groups"):
            print("MaaS groups: " + ", ".join(summary["maas_groups"]))
        if summary.get("desired"):
            print("Desired configuration: " + json.dumps(summary["desired"], sort_keys=True))
        if summary.get("confirmation_target"):
            print("Deletion confirmation target: " + summary["confirmation_target"])
    elif summary.get("organization"):
        organization_id = summary.get("organization_id") or "assigned on creation"
        print(f"Organization: {summary['organization']} ({organization_id})")
        print(f"Identity provider: {summary.get('idp_alias') or '-'}")
        if summary.get("confirmation_target"):
            print("Deletion confirmation target: " + summary["confirmation_target"])
    if summary.get("username"):
        print(
            f"User: {summary['username']} (ID: {summary.get('user_id') or 'assigned on creation'})"
        )
        if summary.get("maas_groups"):
            print(
                f"MaaS organization: {summary['organization_alias']} ({summary['organization_id']})"
            )
            print("AI Grid Tenant User groups: " + ", ".join(summary["maas_groups"]))
            print("MaaS roles: " + ", ".join(summary["maas_roles"]))
    if summary.get("context"):
        print(f"Hosting context: {summary['context']} / namespace: {summary['namespace']}")
    for warning in summary.get("warnings", []):
        print(f"Warning: {warning}")
    for retained in summary.get("retained", []):
        print(f"Retain: {retained}")
    print("Changes:" if summary["actions"] else "No changes needed.")
    for action in summary["actions"]:
        print(f"  - {action}")
    if summary.get("status") == "configured":
        print(
            "Stored configuration verified. "
            "Browser login and MaaS access require separate validation."
        )

    if summary.get("status") == "removed":
        print("Owned resource cleanup verified.")
    if summary.get("status") in ("saved", "catalog-entry-absent"):
        print(
            "Provider catalog verified. Live reconciliation/access/cleanup has not been verified."
        )


def confirm_removal(args: argparse.Namespace, name: str) -> None:
    """Require target-specific confirmation for every destructive CLI invocation."""
    args = invocation(args)
    from ai_grid_e2e.mutations import Confirmation, confirm_target

    confirm_target(
        Confirmation(args.kind, name, getattr(args, "confirm_" + args.kind)),
        interactive=args.interactive,
    )


def replay_arguments(
    args: argparse.Namespace,
    options: RealmOptions | UserOptions | GroupOptions | SubscriptionOptions,
    *,
    apply: bool,
) -> list[str]:
    args = invocation(args)
    if isinstance(options, SubscriptionOptions):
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
    result = [
        args.verb,
        args.kind,
        options.username if isinstance(options, UserOptions) else options.name,
        "--url",
        args.url,
        "--shared-realm",
        options.shared_realm,
        "--apply" if apply else "--dry-run",
    ]
    if args.environment.exists():
        result += ["--environment", str(args.environment.resolve())]
    for flag, value in (
        ("environment-context", args.environment_context),
        ("context", args.context),
        ("namespace", args.namespace),
        ("route", args.route),
        ("deployment", args.deployment),
        ("ca-file", args.ca_file),
        ("kubeconfig", command_context(args).original_kubeconfig),
        ("token-env", args.token_env),
        ("client-id", args.client_id),
        ("client-secret-env", args.client_secret_env),
        ("admin-user-env", args.admin_user_env),
        ("admin-password-env", args.admin_password_env),
        ("admin-secret", args.admin_secret),
        ("auth-realm", args.auth_realm),
    ):
        if value is not None:
            result += ["--" + flag, str(value)]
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
    return result


def require_interactive(args: argparse.Namespace) -> None:
    args = invocation(args)
    if args.interactive and not sys.stdin.isatty():
        raise AgError("Interactive mode requires a terminal; omit -i for automation.")


def ask_yes_no(question: str, reader: Callable[[str], str] | None = None) -> bool:
    read = reader or ask
    while True:
        value = read(question + " [y/N]: ").strip().lower()
        if value in ("", "n", "no"):
            return False
        if value in ("y", "yes"):
            return True
        print("Enter yes or no.", file=sys.stderr)


def confirm_apply(
    args: argparse.Namespace,
    question: str = "Apply these changes?",
    *,
    reader: Callable[[str], str] | None = None,
) -> bool:
    args = invocation(args)
    if args.dry_run:
        return False
    return bool(args.apply or args.interactive and ask_yes_no(question, reader))


def tenant_replay_arguments(args: argparse.Namespace) -> list[str]:
    return invocation(args).replay_flags("tenant")
