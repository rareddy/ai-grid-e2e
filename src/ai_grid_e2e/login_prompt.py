"""Interactive login details, with configuration defaults and hidden password input."""

import argparse
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.secret_prompt import read_secret


@dataclass
class PasswordInput:
    value: str = field(repr=False)


def prompt(label: str, default: str | None = None, *, optional: bool = False) -> str | None:
    suffix = f" [{default}]" if default else ""
    answer = input(label + suffix + ": ").strip()
    if optional and answer == "-":
        return None
    return answer or default


def accepted(label: str) -> bool:
    answer = input(label + " [Y/n]: ").strip().lower()
    if answer not in ("", "y", "yes", "n", "no"):
        raise AgError("Answer yes or no to select login settings.")
    return answer in ("", "y", "yes")


def interactive_login_details(
    args: argparse.Namespace,
    config: dict[str, Any],
    identities: dict[str, Any],
    live: Callable[[str], bool] | None = None,
) -> argparse.Namespace:
    args = invocation(args)
    if args.user_token_env:
        return args
    if (
        config.get("user_token_env")
        and not (args.session or args.username or args.password_env)
        and args.verb != "login"
    ):
        if accepted(f"Use configured end-user token reference {config['user_token_env']}?"):
            args = args.with_options(user_token_env=config["user_token_env"])
            return args
    config.pop("user_token_env", None)
    if not args.session and not args.ephemeral:
        default = "default"
        if identities:
            print("Configured sessions: " + ", ".join(sorted(identities)), file=sys.stderr)
            if len(identities) == 1:
                default = next(iter(identities))
        args = args.with_options(session=prompt("Browser session", default))
    # A session that is already signed in needs no login details.
    if args.session and live is not None and live(args.session):
        print(f"Using signed-in browser session {args.session}.", file=sys.stderr)
        return args
    identity = identities.get(args.session or "default", {})
    defaults = {
        "tenant_url": args.tenant_url or config.get("url"),
        "username": args.username or identity.get("username"),
        "password_env": args.password_env or identity.get("password_env"),
        "login_origin": args.login_origin
        or identity.get("login_origin")
        or config.get("login_origin"),
        "login_idp": args.login_idp or identity.get("login_idp"),
    }
    reuse = False
    if defaults["username"] and defaults["login_origin"]:
        print(
            f"Login defaults for {args.session or 'default'}:\n"
            f"  Tenant gateway: {defaults['tenant_url'] or '(not set)'}\n"
            f"  Username: {defaults['username']}\n"
            f"  Keycloak: {defaults['login_origin']}\n"
            f"  Company IdP: {defaults['login_idp'] or '(domain discovery)'}\n"
            f"  Password variable: {defaults['password_env'] or '(hidden input)'}",
            file=sys.stderr,
        )
        reuse = accepted("Use these login settings?")
    # The gateway is environment configuration; ask only when it's missing.
    if not defaults["tenant_url"]:
        defaults["tenant_url"] = prompt("Tenant gateway HTTPS URL")
    args = args.with_options(tenant_url=defaults["tenant_url"])
    method = prompt("Sign-in method (password=automatic, browser=manual website)", "password")
    if method == "browser":
        args = args.with_options(username=None, password_env=None, login_idp=None)
        args = args.with_options(headed=False)  # Manual browser sign-in is always headed.
        config["manual_login"] = True
        return args
    if method != "password":
        raise AgError("Choose password or browser for the sign-in method.")
    if not reuse:
        defaults["username"] = prompt("Username or company email", defaults["username"])
        # The trusted origin is environment configuration; ask only when it's missing.
        if not defaults["login_origin"]:
            defaults["login_origin"] = prompt("Keycloak HTTPS origin")
    for name, value in defaults.items():
        args = args.with_options(**{name: value})
    if not args.username or not args.login_origin:
        raise AgError("Username and trusted Keycloak origin are required for password login.")
    if not args.password_env or not os.environ.get(args.password_env):
        password = read_secret("End-user password: ")
        if not password:
            raise AgError("A password is required for password login.")
        config["password_input"] = PasswordInput(password)

    return args
