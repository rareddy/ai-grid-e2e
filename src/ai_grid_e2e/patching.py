"""Restricted JSON merge patches translated to explicit provider field masks."""

from copy import deepcopy
from typing import Any

from ai_grid_e2e.errors import AgError

FIELDS = {
    "Models": {
        "spec": {
            "model",
            "replicas",
            "baseRefs",
            "runtime",
            "router",
            "main",
            "scaling",
            "placement",
            "rollout",
        }
    },
    "Subscriptions": {"spec": {"owner", "modelRefs", "priority"}},
    "Tenants": {"metadata": {"name"}, "spec": {"domains"}},
    "Clusters": {"metadata": {"labels", "annotations"}},
}


def merge(original: Any, patch: Any) -> Any:
    """RFC 7396: objects merge, null deletes, arrays replace."""
    if not isinstance(patch, dict):
        return deepcopy(patch)
    result = deepcopy(original) if isinstance(original, dict) else {}
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        else:
            result[key] = merge(result.get(key), value)
    return result


def prepare(service: str, current: dict[str, Any], patch: Any) -> tuple[dict[str, Any], str]:
    if not isinstance(patch, dict) or not patch:
        raise AgError("Provide a nonempty JSON merge patch object.")
    paths = []
    allowed = FIELDS[service]
    for section, fields in patch.items():
        if section not in allowed or not isinstance(fields, dict) or not fields:
            raise AgError("Unsupported patch section; identity/status cannot be patched.")
        for field in fields:
            if field not in allowed[section]:
                raise AgError(f"Unsupported patch field: {section}.{field}.")
            paths.append(section + "." + field)
    version = current.get("metadata", {}).get("version")
    if not version or not str(version).isdigit() or int(version) <= 0:
        raise AgError("Resource has no usable version; refusing an unlocked update.")
    result = merge(current, patch)
    if service == "Models" and {"replicas", "scaling"} <= patch.get("spec", {}).keys():
        raise AgError("Patch replicas or scaling separately.")
    return result, ",".join(sorted(paths))


def verify_patch(expected: dict[str, Any], actual: dict[str, Any], mask: str) -> None:
    """Check the saved fields, tolerating protobuf's omitted zero defaults."""

    def equivalent(left: Any, right: Any) -> bool:
        if isinstance(left, dict) and isinstance(right, dict):
            return all(equivalent(left.get(k), right.get(k)) for k in left.keys() | right.keys())
        if isinstance(left, list) and isinstance(right, list):
            return len(left) == len(right) and all(
                equivalent(a, b) for a, b in zip(left, right, strict=True)
            )
        if left is None or right is None:
            other = right if left is None else left
            return other in (None, False, 0, "", [], {})
        if type(left) is int and isinstance(right, str):
            return str(left) == right
        return bool(left == right)

    for path in mask.split(","):
        left: Any = expected
        right: Any = actual
        for key in path.split("."):
            left = left.get(key) if isinstance(left, dict) else None
            right = right.get(key) if isinstance(right, dict) else None
        if not equivalent(left, right):
            raise AgError("Saved patch fields differ; inspect current state before retrying.")
