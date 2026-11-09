"""Authenticated Connect JSON calls to the provider console/backend."""

import json
import re
import time
from typing import Any

import httpx

from ai_grid_e2e.audit import event
from ai_grid_e2e.errors import AgError, ContractError, HttpStatusError, TransportError
from ai_grid_e2e.responses import ApiResponse, safe_headers


class Provider:
    def __init__(self, http: httpx.Client, token: str) -> None:
        self.http = http
        self.base = str(http.base_url).rstrip("/")
        self._token = token

    def monitoring_get(self, path: str, params: dict[str, str] | None = None) -> Any:
        """Read only the CPA config, datasource discovery and Loki query surfaces."""
        segment = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
        if path != "/api/v1/config" and not re.fullmatch(
            rf"/perses/api/(?:api/v1/projects/{segment}/datasources|"
            rf"proxy/projects/{segment}/datasources/{segment}/loki/api/v1/query(?:_range)?)",
            path,
        ):
            raise AgError("Unsupported provider monitoring operation.")
        fields = {"provider_url": self.base, "method": "GET", "path": path}
        event("api_request", **fields)
        try:
            with self.http.stream(
                "GET",
                path,
                params=params,
                headers={"Authorization": "Bearer " + self._token},
                follow_redirects=False,
            ) as response:
                event("api_response", **fields, status_code=response.status_code)
                if not response.is_success:
                    raise HttpStatusError(
                        f"Provider usage API failed (HTTP {response.status_code}); "
                        "check provider permissions and configured monitoring/datasource. "
                        "Response omitted.",
                        service="provider",
                        status_code=response.status_code,
                        headers=safe_headers(response.headers),
                    )
                raw = bytearray()
                for chunk in response.iter_bytes():
                    raw.extend(chunk)
                    if len(raw) > 16 * 1024 * 1024:
                        raise AgError("Provider usage response exceeded 16 MiB; narrow the query.")
                return json.loads(raw)
        except httpx.HTTPError:
            raise AgError(
                "Provider usage request failed; check connectivity and CA trust."
            ) from None
        except ValueError:
            raise AgError("Provider usage API returned invalid JSON; body omitted.") from None

    def request_raw(self, service: str, procedure: str, payload: dict[str, Any]) -> ApiResponse:
        """Return status/data/evidence without raising on HTTP status or business validation."""
        if (procedure == "ListPlacementClusters" and service == "Models") or (
            procedure == "ListMembers" and service == "Tenants"
        ):
            pass
        elif service not in ("Tenants", "Models", "Subscriptions", "Clusters") or procedure not in (
            "List",
            "Get",
            "Create",
            "Delete",
            "Update",
        ):
            raise AgError("Unsupported provider operation.")
        path = f"/ai_grid.v1.{service}/{procedure}"
        fields = {"provider_url": self.base, "method": "POST", "path": path}
        event("api_request", **fields)
        started = time.monotonic()
        try:
            response = self.http.post(
                path,
                json=payload,
                follow_redirects=False,
                headers={"Authorization": "Bearer " + self._token, "Connect-Protocol-Version": "1"},
            )
        except httpx.HTTPError:
            event("api_error", **fields)
            raise TransportError(
                "Provider request failed; check connectivity and CA trust."
            ) from None
        event("api_response", **fields, status_code=response.status_code)
        try:
            body, valid = response.json(), True
        except ValueError:
            body, valid = None, False
        return ApiResponse(
            response.status_code,
            safe_headers(response.headers),
            body,
            time.monotonic() - started,
            valid,
        )

    def call(
        self, service: str, procedure: str, payload: dict[str, Any], *, optional: bool = False
    ) -> dict[str, Any] | None:
        response = self.request_raw(service, procedure, payload)
        body = response.data
        if not response.valid_json:
            if not response.success:
                raise HttpStatusError(
                    f"Provider {service}/{procedure} failed (HTTP {response.status_code}); "
                    "response omitted.",
                    service="provider",
                    status_code=response.status_code,
                    headers=response.headers,
                )
            raise ContractError("Provider returned non-JSON; check its URL/login.")
        if (
            optional
            and response.status_code == 404
            and isinstance(body, dict)
            and body.get("code") == "not_found"
        ):
            return None
        if not response.success:
            if response.status_code == 404 and procedure == "ListMembers":
                raise HttpStatusError(
                    "Provider membership API is unavailable (HTTP 404); "
                    "the deployed console/backend must support Tenants/ListMembers.",
                    service="provider",
                    status_code=response.status_code,
                    headers=response.headers,
                    product_code=response.product_code,
                )
            raise HttpStatusError(
                f"Provider {service}/{procedure} failed (HTTP {response.status_code}); "
                "response omitted.",
                service="provider",
                status_code=response.status_code,
                product_code=response.product_code,
                headers=response.headers,
            )
        if not isinstance(body, dict):
            raise AgError("Unexpected provider response shape.")
        return body

    def items(self, service: str) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        expected_total: int | None = None
        for offset in range(0, 100000, 100):
            response = self.call(service, "List", {"offset": offset, "limit": 100})
            if response is None:
                raise ContractError("Provider returned no inventory response.")
            batch = response.get("items", [])
            if not isinstance(batch, list) or any(not isinstance(item, dict) for item in batch):
                raise AgError("Unexpected provider list response.")
            size, total = response.get("size", len(batch)), response.get("total")
            if type(size) is not int or size != len(batch) or len(batch) > 100:
                raise AgError("Unexpected provider list size.")
            if total is not None:
                if type(total) is not int or total < 0:
                    raise AgError("Unexpected provider list total.")
                if expected_total is not None and total != expected_total:
                    raise AgError("Provider inventory changed during listing; retry the read.")
                expected_total = total
            result.extend(batch)
            if expected_total is not None:
                if len(result) > expected_total or (
                    len(batch) < 100 and len(result) != expected_total
                ):
                    raise AgError("Provider returned an incomplete or inconsistent list.")
                if len(result) == expected_total:
                    return result
            if len(batch) < 100:
                return result
        raise AgError("Provider pagination limit reached; lookup incomplete.")
