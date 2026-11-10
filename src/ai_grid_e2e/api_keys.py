"""End-user MaaS key transport and private local ownership records.

Supports T-UI-03 prerequisites (RHAI-17180); offline tests are not UI acceptance.
"""

import os
import stat
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ai_grid_e2e.audit import preserve_response, response_event
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.ownership import ReceiptStore
from ai_grid_e2e.private_files import private_directory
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


def _output_state(path: Path) -> tuple[int, ...] | None:
    """Check an existing replacement target without following a symlink."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise AgError("Replacement output must be your private regular file (mode 0600).")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def mint(
    api: TenantAPI,
    inventory: ReceiptStore,
    body: dict[str, Any],
    output: Path,
    *,
    overwrite_secret_file: bool = False,
) -> dict[str, Any]:
    """Save a one-time secret; explicit replacement preserves old data until ready."""
    pending = output
    original = None
    if overwrite_secret_file:
        private_directory(output.parent)
        try:
            original = _output_state(output)
            descriptor, name = tempfile.mkstemp(
                prefix=f".{output.name}.", suffix=".pending", dir=output.parent
            )
            pending = Path(name)
        except OSError:
            raise AgError(
                "Cannot prepare private secret replacement; no key was requested."
            ) from None
    else:
        descriptor = private_file(output)
    try:
        with preserve_response():
            with os.fdopen(descriptor, "w") as stream:
                response = api.request("POST", "/api-keys", body)
                if (
                    not isinstance(response, dict)
                    or not isinstance(response.get("id"), str)
                    or not response["id"]
                    or not isinstance(response.get("key"), str)
                    or not response["key"].strip()
                ):
                    raise TypeError("Invalid key response")
                key_id = response["id"]
                response_event("api_key_created", key_id=key_id)
                # Save the one-time secret before any subsequent network requests.
                stream.write(response["key"] + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            inventory.record(
                {"id": key_id, "name": body["name"], "subscription": body["subscription"]}
            )
            if overwrite_secret_file:
                if _output_state(output) != original:
                    raise AgError("Secret output changed during creation; it was not replaced.")
                os.replace(pending, output)
        key = api.key(key_id)
        if not key or key.get("name") != body["name"] or key.get("status") != "active":
            raise AgError("Created key readback failed; inspect keys before retrying.")
        if key.get("subscription") != body["subscription"]:
            raise AgError("Created key subscription differs; inspect keys before retrying.")
        inventory.record(key)
        return {"status": "created", "id": key_id, "secret_file": str(output)}
    except AgError as error:
        if pending != output and pending.exists() and pending.stat().st_size:
            error.args = (f"{error} New secret retained in {pending}; inspect before retrying.",)
        raise
    except (OSError, KeyError, TypeError):
        raise AgError(
            "Key creation/storage did not complete; inspect keys before retrying. "
            f"Output file retained at {pending if pending.exists() else output}; "
            "the secret cannot be retrieved again."
        ) from None
    finally:
        if pending != output:
            with suppress(OSError):
                if not pending.stat().st_size:
                    pending.unlink()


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
