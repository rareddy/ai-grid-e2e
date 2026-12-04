"""Organization lifecycle exclusively through the cloud provider Tenants API."""

import argparse
import json
from pathlib import Path
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.cli_support import show
from ai_grid_e2e.command_context import Invocation, command_context, invocation
from ai_grid_e2e.configuration import section_settings
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.identity_providers import oidc_identity_provider, realm_issuer
from ai_grid_e2e.mutations import Confirmation, run_mutation
from ai_grid_e2e.organizations import (
    OrganizationOptions,
    apply_organization,
    identity_provider,
    organization_receipts,
    plan_organization,
)
from ai_grid_e2e.organizations import (
    organization_dependencies as organization_dependencies,
)
from ai_grid_e2e.private_files import state_root
from ai_grid_e2e.provider_cli import provider_connection, resolve_provider_target
from ai_grid_e2e.resource_cli import provider_arguments
from ai_grid_e2e.resource_kinds import validate_organization_name


def organization_arguments(command: argparse.ArgumentParser, *, creating: bool) -> None:
    provider_arguments(command)
    writes = command.add_mutually_exclusive_group()
    writes.add_argument("--apply", action="store_true")
    writes.add_argument("--dry-run", action="store_true")
    command.add_argument(
        "--state-dir",
        type=Path,
        default=None,
        help="Ownership directory (default: AG_STATE_DIR/organizations or .state/organizations)",
    )
    if creating:
        command.add_argument("--domain", action="append", help="Company domain; repeat as needed")
        command.add_argument(
            "--realm", help="Existing company realm; broker client must already exist"
        )
        command.add_argument("--keycloak-url", help="Configured HTTPS base URL; no Keycloak calls")
        command.add_argument("--issuer", help="OIDC issuer; alternative to --realm/--keycloak-url")
        command.add_argument("--broker-client-id", default="saas-broker")
        command.add_argument(
            "--client-secret-name", help="Existing CPA Secret name, key client-secret"
        )
        command.add_argument(
            "--idp-config-file", type=Path, help="CPA IdentityProvider JSON, references only"
        )
    else:
        command.add_argument("--allow-unmanaged", action="store_true")
        command.add_argument(
            "--confirm-organization", help="Exact UUID from preview for CI deletion"
        )


def oidc_provider(args: argparse.Namespace) -> tuple[Invocation, dict[str, Any] | None]:
    args = invocation(args)
    if args.idp_config_file:
        if args.realm or args.keycloak_url or args.issuer or args.client_secret_name:
            raise AgError("Use --idp-config-file or the realm/issuer configuration flags.")
        try:
            value = json.loads(args.idp_config_file.read_text())
        except (OSError, ValueError):
            raise AgError("Cannot read CPA IdentityProvider JSON.") from None
    elif args.realm or args.issuer or args.client_secret_name or args.keycloak_url:
        issuer = args.issuer
        if issuer and (args.realm or args.keycloak_url):
            raise AgError("Use --issuer or --realm/--keycloak-url.")
        if not issuer and args.realm:
            base = args.keycloak_url
            if not base:
                base = section_settings(args, "keycloak").get("url")
            if not base and args.interactive:
                base = input("Keycloak HTTPS base URL: ").strip()
            if not base:
                raise AgError("--realm needs --keycloak-url or keycloak.url in configuration.")
            args = args.with_options(keycloak_url=base)
            issuer = realm_issuer(base, args.realm)
        if not issuer:
            raise AgError("Provide an OIDC --issuer or company --realm.")
        if not args.client_secret_name and args.interactive:
            args = args.with_options(
                client_secret_name=input("Existing CPA client Secret name: ").strip()
            )
        if not args.client_secret_name:
            raise AgError("Provide --client-secret-name; the broker client and Secret must exist.")
        value = oidc_identity_provider(
            issuer, args.client_secret_name, client_id=args.broker_client_id
        )
    else:
        return args, None
    return args, identity_provider(value, args.name)


def organization_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    resolve_provider_target(args)
    if not args.name and args.interactive:
        args = args.with_options(name=input("Organization name or UUID: ").strip())
    if not args.name:
        raise AgError("Provide an organization name or UUID.")
    creating = args.verb == "create"
    desired: dict[str, Any] = {}
    if creating:
        if args.interactive and not (args.realm or args.issuer or args.idp_config_file):
            args = args.with_options(
                realm=input(
                    "Existing company realm (Enter for an organization record only): "
                ).strip()
                or None
            )
        if args.interactive and not args.domain:
            answer = input("Company domains (comma-separated, at least one): ")
            args = args.with_options(domain=[d for d in answer.replace(",", " ").split() if d])
        if not args.domain:
            raise AgError(
                "Provide at least one --domain: CPA finds a user's organization, and its "
                "identity provider, by their email domain."
            )
        validate_organization_name(args.name)
        desired = {"metadata": {"name": args.name}, "spec": {"domains": args.domain or []}}
        args, identity = oidc_provider(args)
        if identity:
            desired["spec"]["identityProvider"] = identity
    args = args.with_options(state_dir=args.state_dir or state_root() / "organizations")
    options = OrganizationOptions(
        args.name,
        tuple(args.domain or []) if creating else (),
        desired.get("spec", {}).get("identityProvider") if creating else None,
    )
    with provider_connection(args) as provider:
        inventory = organization_receipts(args.state_dir, provider.base)
        plan = plan_organization(
            provider,
            inventory,
            options,
            removing=not creating,
            allow_unmanaged=getattr(args, "allow_unmanaged", False),
        )
        summary = plan.summary
        existing = plan.existing
        name, target = summary["organization"], summary["confirmation_target"]
        resolved = [
            args.verb,
            "organization",
            str(name) if creating else target,
            "--provider-url",
            provider.base,
            "--environment",
            str(args.environment),
            "--state-dir",
            str(args.state_dir),
            "--output",
            args.output,
        ]
        for flag in (
            "environment_context",
            "provider_context",
            "provider_namespace",
            "provider_route",
            "provider_ca_file",
            "provider_token_env",
            "provider_identity",
        ):
            if getattr(args, flag):
                resolved += ["--" + flag.replace("_", "-"), str(getattr(args, flag))]
        if command_context(args).original_kubeconfig:
            resolved += ["--kubeconfig", str(command_context(args).original_kubeconfig)]
        if creating:
            for domain in args.domain or []:
                resolved += ["--domain", domain]
            for flag in (
                "realm",
                "keycloak_url",
                "issuer",
                "broker_client_id",
                "client_secret_name",
                "idp_config_file",
            ):
                if getattr(args, flag):
                    resolved += ["--" + flag.replace("_", "-"), str(getattr(args, flag))]
        elif args.allow_unmanaged:
            resolved += ["--allow-unmanaged"]

        def apply_changes() -> dict[str, Any]:
            result = apply_organization(
                provider,
                inventory,
                options,
                removing=not creating,
                allow_unmanaged=getattr(args, "allow_unmanaged", False),
                expected_version=existing["metadata"]["version"] if existing else None,
            )
            event(
                "organization_result",
                status=result["status"],
                organization_id=result["organization_id"],
            )
            return result

        run_mutation(
            args,
            summary,
            apply=apply_changes,
            replay_arguments=lambda execute: resolved + ["--apply" if execute else "--dry-run"],
            render=show,
            resource="organization",
            name=str(name),
            existed=existing is not None,
            changed=(existing is None) if creating else (existing is not None),
            confirmation=Confirmation("organization", target, args.confirm_organization)
            if not creating and existing
            else None,
        )
