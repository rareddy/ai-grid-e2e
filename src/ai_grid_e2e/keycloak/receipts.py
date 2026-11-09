"""Read-only validation of historical ownership receipts before realm deletion."""

import json
import re
from typing import Any

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.ownership import OWNER

RECEIPT = "ai-grid-e2e.organization"


def receipt(org: dict[str, Any], shared: str) -> dict[str, Any] | None:
    raw = org.get("attributes", {}).get(RECEIPT)
    if raw is None:
        return None
    try:
        value = json.loads(raw[0]) if isinstance(raw, list) and len(raw) == 1 else None
        if (
            not isinstance(value, dict)
            or value["version"] != 1
            or value["shared_realm"] != shared
            or value["organization_id"] not in (org["id"], "pending")
            or not isinstance(value["owner"], str)
            or org.get("attributes", {}).get(OWNER) != [value["owner"]]
            or not isinstance(value["alias"], str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value["alias"])
            or not (value["realm"] is None or isinstance(value["realm"], str))
            or any(
                type(value[key]) is not bool
                for key in (
                    "created_organization",
                    "created_broker",
                    "created_provider",
                    "created_link",
                )
            )
        ):
            raise ValueError()
        return value
    except (ValueError, KeyError, TypeError):
        raise AgError("Invalid organization ownership inventory; no changes made.") from None
