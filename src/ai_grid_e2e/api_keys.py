"""End-user MaaS key transport and private local ownership records.

Supports T-UI-03 prerequisites (RHAI-17180); offline tests are not UI acceptance.
"""

import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ai_grid_e2e.audit import preserve_response, response_event
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.ownership import ReceiptStore
from ai_grid_e2e.private_files import private_file as private_file
from ai_grid_e2e.tenant import TenantAPI as TenantAPI


def key_receipts(api: TenantAPI, directory: Path) -> ReceiptStore:
    """This signed-in user's key receipts on this gateway; other users never match."""
    return ReceiptStore(
        directory,
        (api.origin, api.identity["sub"]),
        label="API-key",
        fields=("name", "username", "subscription"),
        match=("id", "name", "subscription"),
        optional_match=("username",),
    )


def mint(
    api: TenantAPI, inventory: ReceiptStore, body: dict[str, Any], output: Path
) -> dict[str, Any]:
    descriptor = private_file(output)
    try:
        with preserve_response():
            with os.fdopen(descriptor, "w") as stream:
                response = api.request("POST", "/api-keys", body)
                key_id = response["id"]
                response_event("api_key_created", key_id=key_id)
                # Save the one-time secret before any subsequent network requests.
                stream.write(response["key"] + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            inventory.record(
                {"id": key_id, "name": body["name"], "subscription": body["subscription"]}
            )
        key = api.key(key_id)
        if not key or key.get("name") != body["name"] or key.get("status") != "active":
            raise AgError("Created key readback failed; inspect keys before retrying.")
        if key.get("subscription") != body["subscription"]:
            raise AgError("Created key subscription differs; inspect keys before retrying.")
        inventory.record(key)
        return {"status": "created", "id": key_id, "secret_file": str(output)}
    except (OSError, KeyError, TypeError):
        raise AgError(
            "Key creation/storage did not complete; inspect keys before retrying. "
            "Output file retained; the secret cannot be retrieved again."
        ) from None


def revoke(api: TenantAPI, inventory: ReceiptStore, key: dict[str, Any]) -> dict[str, Any]:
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
