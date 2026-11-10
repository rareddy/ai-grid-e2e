"""Company directory setup and private broker-secret exports; no CPA or cluster writes."""

import hashlib
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.realm import (
    FLAT_ORG_CLAIM,
    RealmOptions,
    RealmPlan,
    apply_realm,
    check_mapper,
    effective_mappers,
    mapper_specs,
    one,
    plan_realm,
    realm_path,
)
from ai_grid_e2e.keycloak.removal import RemovalPlan, plan_removal, remove_realm
from ai_grid_e2e.keycloak.roles import BROKER_ROLES, client_roles, verify_role_scope
from ai_grid_e2e.keycloak.transport import Keycloak, enc
from ai_grid_e2e.ownership import ReceiptStore
from ai_grid_e2e.private_files import private_directory, private_file, secrets_root, state_root


def prepare_directories(path: Path) -> None:
    """Create each missing private parent; mkdir(parents=True) only modes the leaf."""
    missing = []
    current = path
    while not current.exists() and not current.is_symlink():
        missing.append(current)
        current = current.parent
    for directory in reversed(missing):
        private_directory(directory)
    private_directory(path)


def broker_receipts(kc: Keycloak, name: str, directory: Path | None = None) -> ReceiptStore:
    return ReceiptStore(
        directory if directory is not None else state_root() / "realms",
        (kc.base, name),
        label="realm broker export",
        fields=("broker_id", "secret_file", "sha256", "device", "inode"),
        match=("id", "broker_id", "secret_file", "sha256", "device", "inode"),
    )


def export_record(receipts: ReceiptStore) -> dict[str, str] | None:
    if len(receipts.records) > 1:
        raise AgError("Multiple realm broker exports; inspect local ownership state.")
    return dict(next(iter(receipts.records.values()))) if receipts.records else None


def read_export(record: dict[str, str]) -> bytes | None:
    """Read only the same private regular file that this utility created."""
    path = Path(record["secret_file"])
    if not path.is_absolute():
        raise AgError("Invalid broker export path in ownership inventory.")
    if not path.exists() and not path.is_symlink():
        return None
    private_directory(path.parent)
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or str(info.st_dev) != record["device"]
                or str(info.st_ino) != record["inode"]
                or info.st_size > 65536
            ):
                raise AgError("Broker export was replaced or is not private; no cleanup performed.")
            value = stream.read(65537)
        # An empty, same-inode reservation is recoverable after an interrupted save.
        if value and hashlib.sha256(value).hexdigest() != record["sha256"]:
            raise AgError("Broker export contents changed; no cleanup performed.")
        return value
    except OSError:
        raise AgError("Cannot safely read the owned broker export; inspect local files.") from None


@dataclass
class BrokerPlan:
    callback: str
    client: dict[str, Any] | None = field(repr=False)
    roles: list[str]
    mappers: list[dict[str, Any]] = field(repr=False)

    @property
    def actions(self) -> list[str]:
        return (
            ([] if self.client else ["Create company saas-broker client"])
            + ["Create saas-broker role " + name for name in self.roles]
            + ["Add broker mapper for " + mapper["config"]["claim.name"] for mapper in self.mappers]
        )


def plan_broker(kc: Keycloak, options: RealmOptions, realm: dict[str, Any] | None) -> BrokerPlan:
    callback = (
        kc.base
        + "/realms/"
        + enc(options.shared_realm)
        + "/broker/"
        + enc(options.name)
        + "/endpoint"
    )
    mappers, _ = mapper_specs(FLAT_ORG_CLAIM, options.name, native=True)
    if realm is None:
        return BrokerPlan(callback, None, list(BROKER_ROLES), mappers)
    root = realm_path(options.name)
    client = one(kc.api(root + "/clients?clientId=saas-broker"), "company saas-broker client")
    if client is None:
        return BrokerPlan(callback, None, list(BROKER_ROLES), mappers)
    expected = {
        "enabled": True,
        "protocol": "openid-connect",
        "publicClient": False,
        "bearerOnly": False,
        "standardFlowEnabled": True,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": False,
        "clientAuthenticatorType": "client-secret",
    }
    if any(
        client.get(key) != value for key, value in expected.items()
    ) or callback not in client.get("redirectUris", []):
        raise AgError(
            "Existing saas-broker has incompatible settings/callback; it was not changed."
        )
    path = root + "/clients/" + enc(client["id"])
    scopes = kc.api(path + "/default-client-scopes")
    if not {"profile", "email"} <= {scope["name"] for scope in scopes}:
        raise AgError("Existing saas-broker needs profile and email as default client scopes.")
    verify_role_scope(kc, root, client)
    roles = client_roles(kc, root, client)
    existing = effective_mappers(kc, root, client)
    return BrokerPlan(
        callback,
        client,
        [r for r in BROKER_ROLES if r not in roles],
        [m for m in mappers if check_mapper(existing, m)],
    )


@dataclass
class CompanyPlan:
    remote: RealmPlan | RemovalPlan
    record: dict[str, str] | None = field(repr=False)
    secret_file: Path | None
    broker: BrokerPlan | None = field(default=None, repr=False)
    export_needed: bool = False

    @property
    def actions(self) -> list[str]:
        local = []
        if self.broker:
            local = self.broker.actions + (
                ["Save private broker client secret"] if self.export_needed else []
            )
        elif self.record:
            local = ["Remove owned local broker-secret export and receipt"]
        return self.remote.actions + local

    def summary(self) -> dict[str, Any]:
        return {
            **self.remote.summary(),
            "actions": self.actions,
            "broker_client": "saas-broker",
            "secret_file": str(self.secret_file) if self.secret_file else None,
            **({"broker_redirect_uri": self.broker.callback} if self.broker else {}),
        }


def plan_company_realm(
    kc: Keycloak,
    options: RealmOptions,
    *,
    secret_file: Path | None = None,
    state_dir: Path | None = None,
) -> CompanyPlan:
    remote = plan_realm(kc, options)
    realm = remote.state["realm"]
    broker = plan_broker(kc, options, realm)
    receipts = broker_receipts(kc, options.name, state_dir)
    record = export_record(receipts)
    default = (
        secrets_root() / "realms" / receipts.path.stem[:16] / (options.name + "-broker.secret")
    )
    output = (
        (
            secret_file
            if secret_file is not None
            else Path(record["secret_file"])
            if record
            else default
        )
        .expanduser()
        .absolute()
    )
    present = False
    if record:
        if (
            not realm
            or realm.get("id") != record["id"]
            or not broker.client
            or broker.client["id"] != record["broker_id"]
        ):
            raise AgError(
                "Local broker export belongs to another realm/client; inspect before provisioning."
            )
        if str(output) != record["secret_file"]:
            raise AgError("This realm already has a tracked export; reuse its secret_file path.")
        present = bool(read_export(record))
    elif output.exists() or output.is_symlink():
        raise AgError(
            "Broker secret output already exists without a receipt; choose a new --secret-file."
        )
    return CompanyPlan(remote, record, output, broker, not present)


def apply_company_realm(
    kc: Keycloak,
    options: RealmOptions,
    *,
    secret_file: Path | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    store = broker_receipts(kc, options.name, state_dir)
    prepare_directories(store.path.parent)
    with store.locked() as receipts:
        plan = plan_company_realm(kc, options, secret_file=secret_file, state_dir=state_dir)
        assert plan.broker is not None and plan.secret_file is not None
        descriptor = None
        if plan.export_needed:
            prepare_directories(plan.secret_file.parent)
            if plan.record and read_export(plan.record) == b"":
                try:
                    descriptor = os.open(
                        plan.secret_file, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                    )
                    info = os.fstat(descriptor)
                    if (
                        str(info.st_ino) != plan.record["inode"]
                        or str(info.st_dev) != plan.record["device"]
                        or info.st_size
                        or not stat.S_ISREG(info.st_mode)
                        or info.st_uid != os.getuid()
                        or info.st_mode & 0o077
                    ):
                        os.close(descriptor)
                        raise AgError(
                            "Broker export changed before recovery; no file was overwritten."
                        )
                except OSError:
                    raise AgError("Cannot reopen the owned broker export reservation.") from None
            else:
                descriptor = private_file(plan.secret_file)
        recorded = False
        try:
            apply_realm(kc, options)
            realm = kc.api(realm_path(options.name))
            if not isinstance(realm.get("id"), str) or not realm["id"]:
                raise AgError(
                    "Keycloak realm readback lacks its server ID; inspect before retrying."
                )
            broker = plan_broker(kc, options, realm)
            root = realm_path(options.name)
            if broker.client is None:
                kc.api(
                    root + "/clients",
                    "POST",
                    {
                        "clientId": "saas-broker",
                        "enabled": True,
                        "protocol": "openid-connect",
                        "publicClient": False,
                        "bearerOnly": False,
                        "clientAuthenticatorType": "client-secret",
                        "standardFlowEnabled": True,
                        "implicitFlowEnabled": False,
                        "directAccessGrantsEnabled": False,
                        "serviceAccountsEnabled": False,
                        "fullScopeAllowed": True,
                        "redirectUris": [broker.callback],
                        "defaultClientScopes": ["profile", "email"],
                    },
                )
                broker = plan_broker(kc, options, realm)
            if broker.client is None:
                raise AgError("Broker client creation readback failed; inspect before retrying.")
            path = root + "/clients/" + enc(broker.client["id"])
            for role in broker.roles:
                kc.api(path + "/roles", "POST", {"name": role})
            for mapper in broker.mappers:
                kc.api(path + "/protocol-mappers/models", "POST", mapper)
            verified = plan_broker(kc, options, realm)
            if verified.actions:
                raise AgError("Broker configuration readback failed; inspect before retrying.")
            response = kc.api(path + "/client-secret")
            secret = response.get("value") if isinstance(response, dict) else None
            if (
                not isinstance(secret, str)
                or not secret
                or len(secret.encode()) > 65536
                or any(c.isspace() for c in secret)
            ):
                raise AgError("Keycloak did not return a usable broker client secret.")
            value = secret.encode()
            if descriptor is not None:
                info = os.fstat(descriptor)
                record = {
                    "id": realm["id"],
                    "broker_id": broker.client["id"],
                    "secret_file": str(plan.secret_file),
                    "sha256": hashlib.sha256(value).hexdigest(),
                    "device": str(info.st_dev),
                    "inode": str(info.st_ino),
                }
                # Save inode + expected digest before writing. Both an empty reservation
                # and a completed file remain recoverable if saving is interrupted.
                receipts.record(record)
                recorded = True
                with os.fdopen(descriptor, "wb") as stream:
                    descriptor = None
                    stream.write(
                        value
                    )  # Exact bytes: Kubernetes --from-file must not add a newline.
                    stream.flush()
                    os.fsync(stream.fileno())
            elif not plan.record or read_export(plan.record) != value:
                raise AgError(
                    "Saved broker secret differs from Keycloak; "
                    "no file was overwritten or secret rotated."
                )
            return {
                "status": "configured",
                **plan.summary(),
                "actions": [],
                "completed_actions": plan.actions,
            }
        except OSError:
            raise AgError(
                "Cannot save broker secret; inspect realm, export and receipt before retrying."
            ) from None
        finally:
            if descriptor is not None:
                info = os.fstat(descriptor)
                os.close(descriptor)
                if not recorded:
                    try:
                        current = plan.secret_file.lstat()
                        if (current.st_ino, current.st_dev, current.st_size) == (
                            info.st_ino,
                            info.st_dev,
                            0,
                        ):
                            plan.secret_file.unlink()
                    except OSError:
                        pass  # No secret was written; preserve any replacement file.


def plan_company_removal(
    kc: Keycloak,
    name: str,
    shared_realm: str = "saas",
    *,
    allow_unmanaged: bool = False,
    state_dir: Path | None = None,
) -> CompanyPlan:
    remote = plan_removal(kc, name, shared_realm, allow_unmanaged=allow_unmanaged)
    record = export_record(broker_receipts(kc, name, state_dir))
    if record:
        realm = kc.api(realm_path(name), optional=True)
        if realm is not None and realm.get("id") != record["id"]:
            raise AgError(
                "Local broker export belongs to a different realm ID; no cleanup performed."
            )
        read_export(record)
    return CompanyPlan(remote, record, Path(record["secret_file"]) if record else None)


def remove_company_realm(
    kc: Keycloak,
    name: str,
    shared_realm: str = "saas",
    *,
    allow_unmanaged: bool = False,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    store = broker_receipts(kc, name, state_dir)
    prepare_directories(store.path.parent)
    with store.locked() as receipts:
        plan = plan_company_removal(
            kc, name, shared_realm, allow_unmanaged=allow_unmanaged, state_dir=state_dir
        )
        result = remove_realm(kc, name, shared_realm, allow_unmanaged=allow_unmanaged)
        if plan.record:
            if read_export(plan.record) is not None:
                try:
                    Path(plan.record["secret_file"]).unlink()
                except OSError:
                    raise AgError(
                        "Realm removed; local broker export cleanup failed. "
                        "Receipt retained; retry removal."
                    ) from None
            receipts.discard(plan.record["id"])
        return {
            **result,
            "secret_file": str(plan.secret_file) if plan.secret_file else None,
            "completed_actions": plan.actions,
        }
