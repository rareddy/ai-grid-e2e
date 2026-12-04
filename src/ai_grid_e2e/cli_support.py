"""Shared CLI prompts, mutation summaries and error formatting; no domain imports."""

import argparse
import sys
from collections.abc import Callable
from typing import Any

import yaml

from ai_grid_e2e.audit import event
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.errors import AgError, ConfigError


def error_message(error: AgError, *, extra_flags: dict[str, str] | None = None) -> str:
    """Add CLI spellings here while library errors identify configuration fields."""
    flags = {
        "provider.url": "--provider-url",
        "provider.cluster": "--cluster",
        "tenant.url": "--tenant-url",
        "tenant.login-origin": "--login-origin",
        "tenant.login-timeout": "--login-timeout",
    }
    flags.update(extra_flags or {})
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


RESULT_FIELDS = frozenset({"kind", "name", "result", "changed", "dry_run", "warnings"})


def print_desired(desired: Any) -> None:
    print("Desired configuration:")
    text = yaml.safe_dump(desired, sort_keys=True, default_flow_style=False).rstrip("\n")
    for line in text.splitlines():
        print("  " + line)


def show_fields(summary: dict[str, Any], output: str) -> None:
    """Human summary for operations without a dedicated layout: one field per line."""
    for key, value in summary.items():
        if key in RESULT_FIELDS or key == "status" or value is None:
            continue
        label = key
        if isinstance(value, dict):
            print(label + ":")
            for line in yaml.safe_dump(value, sort_keys=True).rstrip("\n").splitlines():
                print("  " + line)
        elif isinstance(value, (list, tuple)):
            print(f"{label}: {', '.join(str(item) for item in value) or '-'}")
        else:
            print(f"{label}: {value}")


def show(summary: dict[str, Any], output: str) -> None:
    """Human plan/result layout for lifecycle operations (text output only)."""
    event("summary", summary=summary)
    if summary.get("identity_contract"):
        print("Identity contract: " + summary["identity_contract"])
    if "keycloak_url" in summary:
        print(f"Keycloak: {summary['keycloak_url']}")
        print(f"Realm: {summary['realm']}")
    if summary.get("model"):
        print(f"Provider: {summary['provider_url']}")
        print(f"Model: {summary['model']}")
        if summary.get("desired"):
            print_desired(summary["desired"])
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
        if summary.get("subscription_id") and summary["subscription_id"] != summary["subscription"]:
            print(f"Subscription ID: {summary['subscription_id']}")
        if summary.get("maas_groups"):
            print("MaaS groups: " + ", ".join(summary["maas_groups"]))
        if summary.get("desired"):
            print_desired(summary["desired"])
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
        if summary.get("organization_id"):
            print(
                f"MaaS organization: {summary['organization_alias']} ({summary['organization_id']})"
            )
        if summary.get("maas_groups"):
            print("AI Grid Tenant User groups: " + ", ".join(summary["maas_groups"]))
        if summary.get("maas_roles"):
            print("MaaS roles: " + ", ".join(summary["maas_roles"]))
    if summary.get("context"):
        print(f"Hosting context: {summary['context']} / namespace: {summary['namespace']}")
    if "groups" in summary and summary.get("broker_client"):
        print("Directory groups: " + (", ".join(summary["groups"]) or "-"))
    if summary.get("broker_secret"):
        secret = summary["broker_secret"]
        print(
            f"CPA broker Secret: {secret['name']} (namespace {secret['namespace']}, "
            f"key {secret['key']}, context {secret['context'] or '-'})"
        )
    if summary.get("idp_config_file"):
        print(
            "Organization IdP config (ag create organization --idp-config-file): "
            + summary["idp_config_file"]
        )
    for retained in summary.get("retained", []):
        print(f"Retain: {retained}")
    if "actions" in summary:
        print("Changes:" if summary["actions"] else "No changes needed.")
    for action in summary.get("actions", []):
        print(f"  - {action}")
    if summary.get("status") == "configured":
        print(
            "Stored configuration verified. "
            "Browser login and MaaS access require separate validation."
        )

    if summary.get("status") == "removed":
        print("Owned resource cleanup verified.")
    if summary.get("status") == "saved" and summary.get("model"):
        print(summary["message"])
    elif summary.get("status") in ("saved", "catalog-entry-absent"):
        print(
            "Provider catalog verified. Live reconciliation/access/cleanup has not been verified."
        )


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


def choose_one(label: str, choices: list[str], reader: Callable[[str], str] | None = None) -> str:
    """Pick one item from a complete list without typing its name.

    One choice is selected automatically; otherwise each is offered as yes/no in order
    (plain list, no numbering), and the first accepted wins.
    """
    if not choices:
        raise AgError(f"No {label} available to choose from.")
    if len(choices) == 1:
        print(f"{label.capitalize()}: {choices[0]} (only one available)", file=sys.stderr)
        return choices[0]
    print(f"Available {label}s:\n" + "\n".join("  " + c for c in choices), file=sys.stderr)
    for choice in choices:
        if ask_yes_no(f"Use {choice}?", reader):
            return choice
    raise AgError(f"No {label} selected.")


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
