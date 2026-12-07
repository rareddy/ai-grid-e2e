"""Utility ownership: local creation receipts and server-side ownership markers.

Both answer one question before a removal: did this utility create this exact
resource? A ``ReceiptStore`` records server-assigned IDs in a private local file
scoped to one target/identity. An ``OwnershipMarker`` is written into the resource
itself on creation, as a CPA annotation or a Keycloak attribute. ``require_owned``
is the single ``allow_unmanaged`` policy shared by every removal.
"""

import hashlib
import json
import re
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.private_files import locked_file, read_private, write_private


def require_owned(
    owned: bool,
    resource: str,
    *,
    allow_unmanaged: bool,
    evidence: str = "utility ownership marker",
    target: str | None = None,
) -> list[str]:
    """Refuse an unowned target unless explicitly allowed; return the warning to show.

    ``evidence`` names what was checked (for example "creation receipt for this CPA");
    ``target`` identifies the resource, for example its name and ID.
    """
    if owned:
        return []
    label = resource + (" " + target if target else "")
    if not allow_unmanaged:
        raise AgError(
            f"{label[:1].upper()}{label[1:]} was not created by this utility "
            f"(no {evidence} found), so it is not removed by default. "
            "To remove it anyway, add --allow-unmanaged; dependency checks and "
            "confirmation still apply."
        )
    return [f"Unmanaged {label}: this utility cannot establish its creator."]


class ReceiptStore:
    """Private per-scope records of resources this utility created.

    Records are keyed by server ID and hold only the allowlisted string fields.
    ``match`` names required fields that must agree with the live resource.
    ``optional_match`` adds checks only when recorded, for metadata unavailable
    until readback. Missing required fields or any mismatch mean unowned.
    """

    def __init__(
        self,
        directory: Path,
        scope: Sequence[str],
        *,
        label: str,
        fields: Sequence[str] = (),
        match: Sequence[str] = ("id",),
        optional_match: Sequence[str] = (),
    ) -> None:
        digest = hashlib.sha256(json.dumps(list(scope)).encode()).hexdigest()
        self.path = directory / (digest + ".json")
        self.label = label
        self.fields = ("id", *fields)
        self.match = tuple(match)
        self.optional_match = tuple(optional_match)
        if not set(("id", *self.match, *self.optional_match)) <= set(self.fields):
            raise ValueError("Receipt matching fields must be allowlisted.")
        self._records: dict[str, dict[str, str]] = {}
        self._held = False
        self._load()

    def _load(self) -> None:
        records: dict[str, Any] = {}
        if self.path.exists() or self.path.is_symlink():
            records = read_private(self.path)
        for key, record in records.items():
            if (
                not isinstance(key, str)
                or not key
                or not isinstance(record, dict)
                or record.get("id") != key
                or set(record) - set(self.fields)
                or any(not isinstance(value, str) for value in record.values())
                or any(not record.get(field) for field in self.match)
            ):
                raise AgError(f"Invalid {self.label} ownership inventory; no changes made.")
        self._records = records

    @property
    def records(self) -> Mapping[str, Mapping[str, str]]:
        return MappingProxyType(
            {key: MappingProxyType(value) for key, value in self._records.items()}
        )

    @contextmanager
    def locked(self) -> Iterator["ReceiptStore"]:
        """Serialize this scope's operations and re-read records under the lock."""
        if self._held:
            yield self
            return
        with locked_file(self.path.with_suffix(".lock")):
            self._held = True
            try:
                self._load()
                yield self
            finally:
                self._held = False

    def owned(self, resource: Mapping[str, Any]) -> bool:
        resource_id = resource.get("id")
        record = self._records.get(resource_id) if isinstance(resource_id, str) else None
        if record is None:
            return False
        return all(
            field in record and resource.get(field) == record[field] for field in self.match
        ) and all(
            resource.get(field) == record[field] for field in self.optional_match if field in record
        )

    def record(self, resource: Mapping[str, Any]) -> None:
        """Persist only allowlisted string metadata; never secrets or responses.

        Writes take the scope lock (unless already held) and re-read first, so
        concurrent stores for one scope never drop each other's receipts.
        """
        entry = {f: resource[f] for f in self.fields if isinstance(resource.get(f), str)}
        if not entry.get("id"):
            raise AgError(f"Cannot record {self.label} ownership without a server ID.")
        with self.locked():
            # A later minimal recovery record must retain metadata learned by readback.
            entry = {**self._records.get(entry["id"], {}), **entry}
            if any(not entry.get(field) for field in self.match):
                raise AgError(
                    f"Cannot record {self.label} ownership without required matching fields."
                )
            records = {**self._records, entry["id"]: entry}
            write_private(self.path, records)
            self._records = records

    def discard(self, resource_id: str) -> None:
        with self.locked():
            if resource_id in self._records:
                records = {k: v for k, v in self._records.items() if k != resource_id}
                write_private(self.path, records)
                self._records = records


class MarkerLocation(Protocol):
    @property
    def key(self) -> str: ...

    def read(self, resource: Mapping[str, Any]) -> str | None: ...

    def write(self, resource: dict[str, Any], token: str) -> None: ...


@dataclass(frozen=True)
class Annotation:
    """CPA catalog objects: a string in ``metadata.annotations``."""

    key: str

    def read(self, resource: Mapping[str, Any]) -> str | None:
        metadata = resource.get("metadata")
        annotations = metadata.get("annotations") if isinstance(metadata, Mapping) else None
        value = annotations.get(self.key) if isinstance(annotations, Mapping) else None
        return value if isinstance(value, str) else None

    def write(self, resource: dict[str, Any], token: str) -> None:
        metadata = resource.get("metadata", {})
        if not isinstance(metadata, dict) or not isinstance(metadata.get("annotations", {}), dict):
            raise AgError("Cannot stamp ownership into malformed metadata/annotations.")
        resource.setdefault("metadata", {}).setdefault("annotations", {})[self.key] = token


@dataclass(frozen=True)
class Attribute:
    """Keycloak representations: a single-valued list in ``attributes``."""

    key: str

    def read(self, resource: Mapping[str, Any]) -> str | None:
        attributes = resource.get("attributes")
        value = attributes.get(self.key) if isinstance(attributes, Mapping) else None
        if isinstance(value, list) and len(value) == 1 and isinstance(value[0], str):
            return value[0]
        return None

    def write(self, resource: dict[str, Any], token: str) -> None:
        if not isinstance(resource.get("attributes", {}), dict):
            raise AgError("Cannot stamp ownership into malformed attributes.")
        resource.setdefault("attributes", {})[self.key] = [token]


@dataclass(frozen=True)
class OwnershipMarker:
    """A random per-resource token, ``ag-<kind>:<32 hex>``, written on creation."""

    kind: str
    location: MarkerLocation

    @property
    def key(self) -> str:
        return self.location.key

    def stamp(self, resource: dict[str, Any]) -> str:
        token = f"ag-{self.kind}:{uuid.uuid4().hex}"
        self.location.write(resource, token)
        return token

    def token(self, resource: Mapping[str, Any]) -> str | None:
        return self.location.read(resource)

    def owns(self, resource: Mapping[str, Any]) -> bool:
        token = self.token(resource)
        return token is not None and bool(re.fullmatch(rf"ag-{self.kind}:[0-9a-f]{{32}}", token))
