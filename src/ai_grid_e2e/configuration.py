"""Shared CLI configuration; authentication remains in the persona-specific transports.

Register only the options a command supports. Loading is intentionally uncached:
provider and directory flows may resolve different isolated cluster connections.
"""

import argparse
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ai_grid_e2e.cli_support import ask
from ai_grid_e2e.cluster_discovery import base_url
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.environment import Environment
from ai_grid_e2e.environment import load_environment as read_environment
from ai_grid_e2e.errors import ConfigError
from ai_grid_e2e.policy import active as protection_policy
from ai_grid_e2e.rendering import OUTPUT_FORMATS

DEFAULT_ENVIRONMENT = Path(".config/ai-grid.yaml")

OPTION_GROUPS: dict[str, tuple[str, ...]] = {
    "diagnostics": ("debug", "verbose"),
    "environment": ("environment", "environment_context"),
    "interaction": ("interactive", "output", "ignore_not_found"),
    "hosting": ("context", "cluster", "kubeconfig"),
    "provider": (
        "provider_context",
        "provider_url",
        "provider_namespace",
        "provider_route",
        "provider_ca_file",
        "provider_token_env",
        "provider_identity",
    ),
    "gateway": ("tenant_url", "tenant_ca_file", "insecure"),
    "login": (
        "session",
        "username",
        "password_env",
        "login_origin",
        "login_idp",
        "browser",
        "headed",
        "login_timeout",
        "user_token_env",
        "discovery_context",
    ),
    "directory": ("namespace", "route", "deployment", "url", "ca_file", "shared_realm"),
    "directory-auth": (
        "admin_secret",
        "token_env",
        "client_id",
        "client_secret_env",
        "admin_user_env",
        "admin_password_env",
        "auth_realm",
    ),
}

_OPTIONS: dict[str, tuple[tuple[str, ...], dict[str, Any]]] = {
    "debug": (
        ("--debug",),
        {
            "action": "store_true",
            "help": "On unexpected errors, show where they happened, "
            "without secrets (also AG_DEBUG=1)",
        },
    ),
    "verbose": (
        ("--verbose", "-v"),
        {
            "action": "count",
            "default": 0,
            "help": "Show more detail on stderr: plans, results, session changes and inference "
            "HTTP status/headers",
        },
    ),
    "interactive": (
        ("--interactive", "-i"),
        {
            "action": "store_true",
            "help": "Prompt for inputs or confirm configured defaults; otherwise run automatically",
        },
    ),
    "environment": (
        ("--environment", "-e"),
        {
            "type": Path,
            "default": DEFAULT_ENVIRONMENT,
            "help": "Config file to use",
        },
    ),
    "environment_context": (
        ("--environment-context",),
        {"help": "Context in the config file to use; defaults to its current-context"},
    ),
    "tenant_url": (
        ("--tenant-url",),
        {"help": "Tenant gateway URL such as https://maas.apps.example.com; overrides tenant.url"},
    ),
    "tenant_ca_file": (
        ("--tenant-ca-file",),
        {"help": "Trusted CA PEM file for tenant HTTPS connections."},
    ),
    "session": (
        ("--session",),
        {
            "help": "Signed-in user session from ag login; also selects "
            "tenant.identities.NAME (default: default)"
        },
    ),
    "username": (("--username",), {"help": "End-user Keycloak username or company email"}),
    "password_env": (("--password-env",), {"help": "Variable holding this end user's password"}),
    "login_origin": (
        ("--login-origin",),
        {"help": "Keycloak URL where automatic login may type the password"},
    ),
    "login_idp": (
        ("--login-idp",),
        {"help": "Company IdP alias for the shared login page, if the email does not find it"},
    ),
    "browser": (
        ("--browser",),
        {"choices": ("chrome", "chromium"), "help": "Automatic login defaults to Chrome"},
    ),
    "headed": (
        ("--headed",),
        {"action": "store_true", "help": "Show the automatic-login browser window"},
    ),
    "login_timeout": (
        ("--login-timeout",),
        {"type": int, "default": 300, "help": "Seconds to wait for browser sign-in (default: 300)"},
    ),
    "insecure": (
        ("--insecure",),
        {
            "action": "store_true",
            "help": "Skip gateway HTTPS verification for this command (test environments)",
        },
    ),
    "user_token_env": (
        ("--user-token-env",),
        {"help": "Variable holding the end user's SSO access token"},
    ),
    "discovery_context": (
        ("--discovery-context",),
        {"help": "Kube context used only to find the tenant gateway URL"},
    ),
    "context": (
        ("--context",),
        {"help": "Kube context of the cluster to use; must be listed in the config file"},
    ),
    "cluster": (("--cluster",), {"help": "Hosting cluster from the environment"}),
    "kubeconfig": (
        ("--kubeconfig",),
        {
            "type": Path,
            "help": "Kubeconfig file holding the environment's contexts; "
            "otherwise KUBECONFIG or ~/.kube/config.",
        },
    ),
    "provider_context": (
        ("--provider-context",),
        {"help": "Provider hosting kubeconfig context; must be listed in the environment"},
    ),
    "provider_url": (
        ("--provider-url",),
        {"help": "HTTPS provider URL; otherwise discover its Route"},
    ),
    "provider_namespace": (
        ("--provider-namespace",),
        {"help": "Namespace hosting the provider console Route."},
    ),
    "provider_route": (
        ("--provider-route",),
        {"help": "Provider console Route name for endpoint discovery."},
    ),
    "provider_ca_file": (
        ("--provider-ca-file",),
        {"help": "Trusted CA PEM file for provider HTTPS connections."},
    ),
    "provider_token_env": (
        ("--provider-token-env",),
        {"help": "Variable holding the provider OpenShift token"},
    ),
    "provider_identity": (
        ("--provider-identity",),
        {
            "metavar": "NAME",
            "help": "Configured provider.identities entry whose token-env authenticates API calls",
        },
    ),
    "namespace": (
        ("--namespace", "-n"),
        {"help": "Namespace hosting Keycloak for endpoint/credential discovery."},
    ),
    "route": (("--route",), {"help": "Keycloak Route name for endpoint discovery."}),
    "deployment": (
        ("--deployment",),
        {"help": "Deployment to inspect for startup import warnings"},
    ),
    "url": (("--url",), {"help": "HTTPS Keycloak base URL; otherwise discover from the Route"}),
    "ca_file": (("--ca-file",), {"help": "Trusted Keycloak CA PEM file"}),
    "shared_realm": (
        ("--shared-realm",),
        {"help": "Shared Keycloak realm used for broker/dependency checks where applicable."},
    ),
    "admin_secret": (("--admin-secret",), {"help": "Bootstrap Secret; read only when needed"}),
    "token_env": (
        ("--token-env",),
        {
            "default": "AI_GRID_KEYCLOAK_TOKEN",
            "help": "Environment variable containing a Keycloak administrator access token.",
        },
    ),
    "client_id": (("--client-id",), {"help": "Administrator service-account client ID"}),
    "client_secret_env": (
        ("--client-secret-env",),
        {
            "default": "AI_GRID_KEYCLOAK_CLIENT_SECRET",
            "help": "Environment variable containing the Keycloak admin client secret.",
        },
    ),
    "admin_user_env": (
        ("--admin-user-env",),
        {
            "default": "AI_GRID_KEYCLOAK_ADMIN_USER",
            "help": "Environment variable containing the Keycloak administrator username.",
        },
    ),
    "admin_password_env": (
        ("--admin-password-env",),
        {
            "default": "AI_GRID_KEYCLOAK_ADMIN_PASSWORD",
            "help": "Environment variable containing the Keycloak administrator password.",
        },
    ),
    "auth_realm": (
        ("--auth-realm",),
        {
            "default": "master",
            "help": "Keycloak realm used to authenticate the directory administrator.",
        },
    ),
    "output": (
        ("--output", "-o"),
        {
            "choices": list(OUTPUT_FORMATS),
            "default": "text",
            "help": "Output format: text (default human table/summary), json, yaml or name.",
        },
    ),
    "ignore_not_found": (
        ("--ignore-not-found",),
        {
            "action": "store_true",
            "help": "Succeed without changes when the target does not exist.",
        },
    ),
}


def add_common_arguments(command: argparse.ArgumentParser, *names: str) -> None:
    """Register canonical options and identify their shared documentation group."""
    for name in names:
        flags, options = _OPTIONS[name]
        action = command.add_argument(*flags, **options)
        action.configuration_group = next(  # type: ignore[attr-defined]
            group for group, members in OPTION_GROUPS.items() if name in members
        )


def load_environment(args: argparse.Namespace) -> Environment | None:
    """Load the selected Grid context; only the default file may be absent."""
    args = invocation(args)
    state = args.state
    if state.environment_loaded:
        protection_policy.set(state.environment.protected if state.environment else {})
        return state.environment
    if not args.environment.exists():
        if args.environment != DEFAULT_ENVIRONMENT or args.environment_context:
            raise ConfigError("The selected environment file does not exist.")
        protection_policy.set({})
        state.environment_loaded = True
        return None
    environment = read_environment(args.environment, args.environment_context)
    if state.original_kubeconfig:
        kubeconfig = Path(state.original_kubeconfig).expanduser().resolve()
        if not kubeconfig.is_file():
            raise ConfigError("The selected kubeconfig file does not exist.")
        environment.kubeconfig = str(kubeconfig)
    protection_policy.set(getattr(environment, "protected", {}))
    state.environment = environment
    state.environment_loaded = True
    return environment


def section_settings(args: argparse.Namespace, section: str) -> dict[str, Any]:
    """Copy one configuration section; never resolve credentials as a side effect."""
    args = invocation(args)
    environment = load_environment(args)
    return dict(getattr(environment, section)) if environment else {}


def gateway_settings(args: argparse.Namespace, configured: dict[str, Any]) -> dict[str, Any]:
    """Merge gateway overrides without importing sign-in or browser machinery."""
    args = invocation(args)
    result = configured.copy()
    for name in ("tenant_url", "tenant_ca_file"):
        value = getattr(args, name)
        if value is not None:
            result[name.removeprefix("tenant_")] = value
    return result


def resolve_gateway(args: argparse.Namespace, configured: dict[str, Any]) -> str:
    """Validate a gateway origin, prompting only when explicitly interactive."""
    args = invocation(args)
    gateway = configured.get("url")
    if not gateway and args.interactive:
        gateway = ask("Tenant gateway HTTPS URL: ").strip()
    if not gateway:
        raise ConfigError("Provide --tenant-url or tenant.url in the environment configuration.")
    gateway = base_url(gateway)
    if urlsplit(gateway).path:
        raise ConfigError("Tenant URL must be an HTTPS origin without a path.")
    return gateway
