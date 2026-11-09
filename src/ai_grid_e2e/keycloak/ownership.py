"""Server-side ownership markers for reversible utility provisioning."""

import json
import uuid
from typing import Any

from ai_grid_e2e.errors import AgError

OWNER = "ai-grid-e2e.owner"
INVENTORY = "ai-grid-e2e.ownership"


def inventory(realm: dict[str, Any], name: str) -> dict[str, Any] | None:
    raw = realm.get("attributes", {}).get(INVENTORY)
    if raw is None:
        return None
    try:
        value = json.loads(raw)
        if (
            value["version"] != 1
            or value["realm"] != name
            or not isinstance(value["created_realm"], bool)
            or not isinstance(value["shared_realm"], str)
            or not isinstance(value["owner"], str)
            or not value["owner"].startswith(name + ":")
        ):
            raise ValueError()
        return dict(value)
    except (ValueError, TypeError, KeyError):
        raise AgError("Invalid utility ownership inventory; no changes made.") from None


def new_inventory(name: str, shared: str, *, created: bool) -> dict[str, Any]:
    return {
        "version": 1,
        "realm": name,
        "shared_realm": shared,
        "created_realm": created,
        "owner": name + ":" + uuid.uuid4().hex,
    }


def encoded(value: dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True)
