"""Response evidence for assertions; credentials and arbitrary headers are excluded."""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

SAFE_HEADERS = frozenset(
    {
        "content-type",
        "retry-after",
        "x-request-id",
        "traceparent",
        "x-ratelimit-limit",
        "x-ratelimit-remaining",
        "x-ratelimit-reset",
        "ratelimit-limit",
        "ratelimit-remaining",
        "ratelimit-reset",
        "x-ai-grid-cluster",
        "x-ai-grid-serving-cluster",
        "x-serving-cluster",
        "x-served-by",
    }
)


def safe_headers(headers: Any) -> dict[str, str]:
    if not isinstance(headers, Mapping):
        return {}
    return {
        str(k).lower(): str(v)[:512] for k, v in headers.items() if str(k).lower() in SAFE_HEADERS
    }


def error_code(body: Any) -> str | None:
    if not isinstance(body, dict):
        return None
    error = body.get("error", body)
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", code) else None


@dataclass(frozen=True)
class ApiResponse:
    status_code: int
    headers: dict[str, str]
    data: Any = field(repr=False)
    elapsed_seconds: float = 0.0
    valid_json: bool = True

    @property
    def success(self) -> bool:
        return 200 <= self.status_code < 300

    @property
    def product_code(self) -> str | None:
        return error_code(self.data)
