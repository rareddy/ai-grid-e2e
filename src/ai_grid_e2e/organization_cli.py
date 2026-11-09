"""Organization lifecycle exclusively through the cloud provider Tenants API."""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from ai_grid_e2e.api_keys import private_file
from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.configuration import section_settings
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.patching import verify_patch
from ai_grid_e2e.policy import is_protected
from ai_grid_e2e.private_files import locked_file, state_root
from ai_grid_e2e.provider import Provider
from ai_grid_e2e.provider_cli import provider_connection, resolve_provider_target
from ai_grid_e2e.resource_cli import provider_arguments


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


def oidc_provider(args: argparse.Namespace) -> dict[str, Any] | None:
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
            args.keycloak_url = base
            issuer = base.rstrip("/") + "/realms/" + quote(args.realm, safe="")
        if not issuer:
            raise AgError("Provide an OIDC --issuer or company --realm.")
        if not args.client_secret_name and args.interactive:
            args.client_secret_name = input("Existing CPA client Secret name: ").strip()
        if not args.client_secret_name:
            raise AgError("Provide --client-secret-name; the broker client and Secret must exist.")
        root = issuer.rstrip("/") + "/protocol/openid-connect"
        value = {
            "config": {
                "clientId": args.broker_client_id,
                "clientSecretSecretName": args.client_secret_name,
                "issuer": issuer,
                "authorizationUrl": root + "/auth",
                "tokenUrl": root + "/token",
                "userInfoUrl": root + "/userinfo",
                "jwksUrl": root + "/certs",
                "logoutUrl": root + "/logout",
            }
        }
    else:
        return None
    allowed = {
        "clientId",
        "clientSecretSecretName",
        "issuer",
        "authorizationUrl",
        "tokenUrl",
        "defaultScopes",
        "userInfoUrl",
        "jwksUrl",
        "logoutUrl",
        "validateSignature",
    }
    if (
        not isinstance(value, dict)
        or set(value) - {"title", "description", "enabled", "config"}
        or not isinstance(value.get("config"), dict)
        or set(value["config"]) - allowed
    ):
        raise AgError("Invalid CPA IdP fields; provide Secret references, never secret values.")
    config = value["config"]
    for field in (
        "clientId",
        "clientSecretSecretName",
        "issuer",
        "authorizationUrl",
        "tokenUrl",
        "jwksUrl",
    ):
        if not isinstance(config.get(field), str) or not config[field].strip():
            raise AgError(f"CPA IdP configuration requires {field}.")
    for field in ("issuer", "authorizationUrl", "tokenUrl", "jwksUrl", "userInfoUrl", "logoutUrl"):
        if config.get(field):
            url = urlsplit(config[field])
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username
                or url.password
                or url.query
                or url.fragment
            ):
                raise AgError("OIDC URLs must use HTTPS without credentials, query or fragment.")
    value.setdefault("title", args.name)
    value.setdefault("enabled", True)
    config.setdefault("defaultScopes", "openid profile email")
    config.setdefault("validateSignature", True)
    return value


class OrganizationInventory:
    """Local creation receipts scoped to CPA endpoint and server-assigned UUID."""

    def __init__(self, directory: Path, origin: str) -> None:
        self.path = directory / (hashlib.sha256(origin.encode()).hexdigest() + ".json")
        self.records: dict[str, Any] = {}
        if self.path.exists():
            try:
                if self.path.is_symlink() or self.path.stat().st_mode & 0o077:
                    raise AgError("Organization inventory must be private (mode 0600).")
                self.records = json.loads(self.path.read_text())
                if not isinstance(self.records, dict):
                    raise ValueError()
            except (OSError, ValueError):
                raise AgError("Cannot read organization ownership inventory.") from None

    def save(self) -> None:
        temporary = self.path.with_suffix("." + os.urandom(8).hex() + ".tmp")
        try:
            with os.fdopen(private_file(temporary), "w") as stream:
                json.dump(self.records, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except OSError:
            raise AgError(
                "Could not save organization receipt; inspect state before retrying."
            ) from None


def organization_dependencies(provider: Provider, organization: dict[str, Any]) -> None:
    for item in provider.items("Subscriptions"):
        org = item.get("spec", {}).get("organization", {}).get("id")
        if not isinstance(org, str) or not org:
            raise AgError("Invalid subscription organization inventory; cleanup blocked.")
        if org == organization["id"]:
            raise AgError("Organization has subscriptions; remove them first.")
    page = provider.call(
        "Tenants", "ListMembers", {"id": organization["id"], "offset": 0, "limit": 1}
    )
    if not isinstance(page, dict) or not isinstance(page.get("items", []), list):
        raise AgError("Member inventory is unavailable; cleanup blocked.")
    total = page.get("total", len(page.get("items", [])))
    if type(total) is not int or total < 0:
        raise AgError("Invalid member inventory; cleanup blocked.")
    if total or page.get("items"):
        raise AgError("Organization has members; remove memberships before cleanup.")


def organization_command(args: argparse.Namespace) -> None:
    resolve_provider_target(args)
    if not args.name and args.interactive:
        args.name = input("Organization name or UUID: ").strip()
    if not args.name:
        raise AgError("Provide an organization name or UUID.")
    creating = args.verb == "create"
    desired: dict[str, Any] = {}
    if creating:
        if args.interactive and not (args.realm or args.issuer or args.idp_config_file):
            args.realm = (
                input("Existing company realm (Enter for an organization record only): ").strip()
                or None
            )
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", args.name):
            raise AgError("CPA organization names must be lowercase DNS names.")
        desired = {"metadata": {"name": args.name}, "spec": {"domains": args.domain or []}}
        identity = oidc_provider(args)
        if identity:
            desired["spec"]["identityProvider"] = identity
    args.state_dir = args.state_dir or state_root() / "organizations"
    with provider_connection(args) as provider:
        directory = args.state_dir
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock_path = directory / (hashlib.sha256(provider.base.encode()).hexdigest() + ".lock")
        with locked_file(lock_path):
            inventory = OrganizationInventory(directory, provider.base)
            matches = [
                item
                for item in provider.items("Tenants")
                if args.name in (item.get("id"), item.get("metadata", {}).get("name"))
            ]
            if len(matches) > 1:
                raise AgError("Organization name/UUID is ambiguous.")
            existing = None
            if matches:
                response = provider.call("Tenants", "Get", {"id": matches[0]["id"]})
                existing = response.get("object") if response else None
                if not existing or existing.get("id") != matches[0]["id"]:
                    raise AgError("CPA did not verify the selected organization UUID.")
            target = existing["id"] if existing else args.name
            name = existing.get("metadata", {}).get("name", "") if existing else args.name
            if is_protected("organization", str(name)) or is_protected("organization", args.name):
                raise AgError("System/shared and seeded organizations are protected.")
            if creating and existing:
                verify_patch(desired, existing, "metadata.name,spec.domains,spec.identityProvider")
            if not creating and existing:
                if existing["id"] not in inventory.records and not args.allow_unmanaged:
                    raise AgError(
                        "Organization lacks a local CPA creation receipt; review --allow-unmanaged."
                    )
                version = existing.get("metadata", {}).get("version")
                if type(version) is not int or version < 1:
                    raise AgError(
                        "Organization has no usable CPA version; refusing unlocked deletion."
                    )
                organization_dependencies(provider, existing)
            summary = {
                "status": "preview",
                "operation": args.verb + "-organization",
                "organization": name,
                "organization_id": existing["id"] if existing else None,
                "provider_url": provider.base,
                "confirmation_target": target if not creating else None,
                "identity_provider": bool(desired.get("spec", {}).get("identityProvider"))
                if creating
                else None,
            }
            deferred = (
                args.output == "json" and not args.dry_run and (args.apply or args.interactive)
            )
            event("organization_plan", **summary)
            print(json.dumps(summary, indent=2), file=sys.stderr if deferred else sys.stdout)
            apply = args.apply and not args.dry_run
            if args.interactive and not args.dry_run and not apply:
                apply = input("Apply these changes? [y/N]: ").strip().lower() in ("y", "yes")
            if apply and not creating and existing:
                confirm = args.confirm_organization
                if confirm is None and args.interactive:
                    confirm = input(f"Type organization UUID {target} to delete it: ").strip()
                if confirm != target:
                    raise AgError(
                        "Deletion requires confirmation: --confirm-organization with exact UUID."
                    )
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
                "--apply" if apply else "--dry-run",
            ]
            for flag in (
                "environment_context",
                "provider_context",
                "provider_namespace",
                "provider_route",
                "provider_ca_file",
                "provider_token_env",
            ):
                if getattr(args, flag):
                    resolved += ["--" + flag.replace("_", "-"), str(getattr(args, flag))]
            if args.original_kubeconfig:
                resolved += ["--kubeconfig", str(args.original_kubeconfig)]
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
            event("execution", apply=apply, **replay(resolved))
            if not apply:
                if deferred:
                    print(json.dumps(summary, indent=2))
                return
            if creating and not existing:
                response = provider.call("Tenants", "Create", {"object": desired})
                created = response.get("object", {}) if response else {}
                if not isinstance(created.get("id"), str) or not created["id"]:
                    raise AgError("CPA create did not return a UUID; inspect before retrying.")
                inventory.records[created["id"]] = {"name": name, "created": True}
                inventory.save()
                verified = provider.call("Tenants", "Get", {"id": created["id"]})
                if not verified or verified.get("object", {}).get("id") != created["id"]:
                    raise AgError("Created organization UUID was not verified.")
                verify_patch(
                    desired, verified["object"], "metadata.name,spec.domains,spec.identityProvider"
                )
                summary.update(status="saved", organization_id=created["id"])
            elif creating:
                summary["status"] = "unchanged"
            elif existing:
                current = provider.call("Tenants", "Get", {"id": target})
                if not current or current.get("object") != existing:
                    raise AgError("Organization changed after preview; retry.")
                organization_dependencies(provider, existing)
                provider.call(
                    "Tenants", "Delete", {"id": target, "version": existing["metadata"]["version"]}
                )
                if provider.call("Tenants", "Get", {"id": target}, optional=True) is not None:
                    raise AgError("Organization still exists after CPA deletion.")
                inventory.records.pop(target, None)
                inventory.save()
                summary["status"] = "removed"
            else:
                summary["status"] = "absent"
            event(
                "organization_result",
                status=summary["status"],
                organization_id=summary["organization_id"],
            )
            print(json.dumps(summary, indent=2))
