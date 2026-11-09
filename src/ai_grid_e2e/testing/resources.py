"""Per-run ownership and cleanup around the existing API-key utility functions."""

import os
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from ai_grid_e2e.api_keys import key_receipts, mint, revoke
from ai_grid_e2e.audit import event
from ai_grid_e2e.connections import http_client, tls_context
from ai_grid_e2e.errors import AgError, HttpStatusError
from ai_grid_e2e.inference import build_chat_request, chat
from ai_grid_e2e.private_files import (
    private_directory,
    private_file,
    secrets_root,
    state_root,
    write_private,
)
from ai_grid_e2e.responses import ApiResponse
from ai_grid_e2e.tenant import TenantAPI


@dataclass(frozen=True)
class CreatedKey:
    id: str
    name: str
    secret_file: Path = field(repr=False)
    endpoint: str | None = None


class OwnedTestKey:
    """One uniquely named key; cleanup is registered before its creation is attempted."""

    def __init__(self, api: TenantAPI, run_id: str, subscription: str) -> None:
        self.api = api
        self.run_id = run_id
        self.name = f"qe-{run_id}"
        self.subscription = subscription
        self.description = f"AI Grid E2E {run_id}"
        self.directory = (state_root() / "test-runs") / run_id
        self.secret_file = (secrets_root() / "test-runs") / run_id / "api-key"
        for directory in (state_root(), self.directory.parent, self.directory):
            private_directory(directory)
        for directory in (
            secrets_root(),
            self.secret_file.parent.parent,
            self.secret_file.parent,
        ):
            private_directory(directory)
        self.inventory = key_receipts(api, self.directory / "api-keys")
        self.attempted = False
        self.before_ids: set[str] = set()
        self.receipt: dict[str, Any] = {
            "run_id": run_id,
            "gateway": api.origin,
            "subject": api.identity["sub"],
            "name": self.name,
            "subscription": subscription,
            "state_dir": str(self.inventory.path.parent),
            "status": "prepared",
        }
        self.save_receipt()

    def save_receipt(self) -> None:
        write_private(self.directory / "run.json", self.receipt)

    def begin(self) -> dict[str, str]:
        if self.attempted:
            raise AgError("This smoke run already attempted key creation; do not retry it.")
        keys = self.api.keys()
        if any(key.get("name") == self.name for key in keys):
            raise AgError("Smoke key name already exists; refusing to reuse or delete it.")
        self.before_ids = {key["id"] for key in keys}
        self.receipt["status"] = "creation-attempted"
        self.receipt["preexisting_ids"] = sorted(self.before_ids)
        self.save_receipt()
        self.attempted = True
        return {
            "name": self.name,
            "subscription": self.subscription,
            "description": self.description,
            "expiresIn": "1d",
        }

    def record_created(self, key_id: str) -> None:
        if not isinstance(key_id, str) or not key_id or key_id in self.before_ids:
            raise AgError("Creation did not return a new key ID.")
        self.inventory.record({"id": key_id, "name": self.name, "subscription": self.subscription})
        self.receipt.update(status="created", key_id=key_id)
        self.save_receipt()

    def create(self) -> CreatedKey:
        """Use the same mint function as ag create api-key, with no subprocesses."""
        body = self.begin()
        result = mint(self.api, self.inventory, body, self.secret_file)
        self.record_created(result["id"])
        return CreatedKey(result["id"], self.name, self.secret_file)

    def save_ui_secret(self, secret: str) -> None:
        """Store the secret actually displayed by the UI, outside test reports."""
        if not secret or any(character.isspace() for character in secret):
            raise AgError("The portal did not display a usable one-time key.")
        descriptor = private_file(self.secret_file)
        with os.fdopen(descriptor, "w") as stream:
            stream.write(secret + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    def cleanup(self) -> None:
        """Revoke only this run's key, including a known partial-create response."""
        if not self.attempted:
            return
        try:
            records = list(self.inventory.records.values())
            if not records:
                # A POST may have succeeded before mint could save the receipt.
                # Recover only an exact nonce/name/subscription/description match
                # absent from the inventory taken before this run's attempt.
                matches = [
                    key
                    for key in self.api.keys()
                    if key["id"] not in self.before_ids
                    and key.get("name") == self.name
                    and key.get("subscription") == self.subscription
                    and key.get("description") == self.description
                ]
                if len(matches) != 1:
                    raise AgError(
                        "Cannot prove the outcome of key creation; inspect the private run receipt "
                        "and tenant key inventory before retrying."
                    )
                self.record_created(matches[0]["id"])
                records = list(self.inventory.records.values())
            for record in records:
                current = self.api.key(record["id"])
                if current is None:
                    raise AgError("Created key is inaccessible; revocation cannot be confirmed.")
                revoke(self.api, self.inventory, current)
            self.receipt["status"] = "revoked"
            self.save_receipt()
            self.secret_file.unlink(missing_ok=True)
            event("smoke_cleanup", run_id=self.run_id, status="revoked")
        except Exception as error:
            self.receipt["status"] = "cleanup-required"
            cause: dict[str, Any] = {"exception_type": type(error).__name__}
            if isinstance(error, HttpStatusError):
                cause.update(status_code=error.status_code, product_code=error.product_code)
            self.receipt.setdefault("cleanup_error", cause)
            with suppress(Exception):
                self.save_receipt()
            with suppress(Exception):
                event("smoke_cleanup", run_id=self.run_id, status="cleanup-required", **cause)
            raise AgError(
                f"Key cleanup is unconfirmed; keep {self.directory}/run.json and its ownership "
                "inventory for recovery. The one-time key expires after one day."
            ) from None


@contextmanager
def inference_client(config: dict[str, Any]) -> Iterator[httpx.Client]:
    """A separate verified-TLS client; never send the browser's SSO credentials to inference."""
    verify = tls_context(config.get("ca_file"), label="configured tenant")
    with http_client(verify=verify, timeout=120, network=config.get("network")) as http:
        yield http


def query_model(
    http: httpx.Client, endpoint: str, key: CreatedKey, model: str
) -> tuple[list[dict[str, Any]], list[ApiResponse]]:
    """Use the existing chat transport once; never log the key or response content."""
    try:
        secret = key.secret_file.read_text().strip()
    except OSError:
        raise AgError("Cannot read this run's private API-key file.") from None
    if not secret or any(character.isspace() for character in secret):
        raise AgError("This run's API-key file is empty or invalid.")
    evidence: list[ApiResponse] = []

    def record_response(response: ApiResponse) -> None:
        evidence.append(response)
        event(
            "smoke_inference_response",
            status_code=response.status_code,
            headers=response.headers,
            elapsed_seconds=response.elapsed_seconds,
        )

    responses = list(
        chat(
            http,
            endpoint,
            secret,
            build_chat_request(
                model,
                {
                    "model": model,
                    "messages": [{"role": "user", "content": "Say hello."}],
                    "max_tokens": 32,
                    "stream": False,
                },
            ),
            evidence=record_response,
        )
    )
    return responses, evidence
