"""End-user MaaS key transport and private local ownership records.

Supports T-UI-03 prerequisites (RHAI-17180); offline tests are not UI acceptance.
"""

import hashlib
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ai_grid_e2e.audit import event
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.private_files import private_file as private_file
from ai_grid_e2e.tenant import TenantAPI as TenantAPI


class KeyInventory:
    def __init__(self, api: TenantAPI, directory: Path) -> None:
        self.api = api
        scope = json.dumps([api.origin, api.identity["sub"]])
        self.path = directory / (hashlib.sha256(scope.encode()).hexdigest() + ".json")
        self.records: dict[str, Any] = {}
        if self.path.exists():
            try:
                if self.path.stat().st_mode & 0o077:
                    raise AgError("API-key ownership inventory needs mode 0600.")
                self.records = json.loads(self.path.read_text())
            except (OSError, ValueError):
                raise AgError("Cannot read API-key ownership inventory.") from None

    def save(self, key: dict[str, Any]) -> None:
        # Explicit metadata allowlist: creation responses must never be persisted here.
        record = {
            field: key[field]
            for field in ("id", "name", "username", "subscription")
            if field in key
        }
        self.records[key["id"]] = record
        temporary = self.path.with_suffix("." + os.urandom(8).hex() + ".tmp")
        descriptor = private_file(temporary)
        try:
            with os.fdopen(descriptor, "w") as stream:
                json.dump(self.records, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except OSError:
            raise AgError("Could not save API-key inventory; key may exist.") from None

    def owned(self, key: dict[str, Any]) -> bool:
        record = self.records.get(key["id"])
        return bool(record and all(key.get(field) == value for field, value in record.items()))


def mint(
    api: TenantAPI, inventory: KeyInventory, body: dict[str, Any], output: Path
) -> dict[str, Any]:
    descriptor = private_file(output)
    try:
        with os.fdopen(descriptor, "w") as stream:
            response = api.request("POST", "/api-keys", body)
            key_id = response["id"]
            event("api_key_created", key_id=key_id)
            # Save the one-time secret before any subsequent network requests.
            stream.write(response["key"] + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        inventory.save({"id": key_id, "name": body["name"], "subscription": body["subscription"]})
        key = api.key(key_id)
        if not key or key.get("name") != body["name"] or key.get("status") != "active":
            raise AgError("Created key readback failed; inspect keys before retrying.")
        if key.get("subscription") != body["subscription"]:
            raise AgError("Created key subscription differs; inspect keys before retrying.")
        inventory.save(key)
        return {"status": "created", "id": key_id, "secret_file": str(output)}
    except (OSError, KeyError, TypeError):
        raise AgError(
            "Key creation/storage did not complete; inspect keys before retrying. "
            "Output file retained; the secret cannot be retrieved again."
        ) from None


def revoke(api: TenantAPI, inventory: KeyInventory, key: dict[str, Any]) -> dict[str, Any]:
    current = api.key(key["id"])
    if current is None:
        return {"status": "absent-or-inaccessible", "id": key["id"]}
    if not inventory.owned(current):
        raise AgError("Key lacks this signed-in user's utility ownership inventory.")
    if current.get("status") != "revoked":
        api.request("DELETE", "/api-keys/" + quote(key["id"], safe=""))
    observed = api.key(key["id"])
    if observed is None or observed.get("status") != "revoked":
        raise AgError("Key revocation is not confirmed by the tenant API.")
    return {
        "status": "revoked",
        "id": key["id"],
        "warning": "Inference denial may lag until the gateway authorization cache expires.",
    }
