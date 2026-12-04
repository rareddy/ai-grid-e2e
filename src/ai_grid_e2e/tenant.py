"""Authenticated tenant API client shared by resource utilities.

Accepts a user token HTTP client or an isolated portal browser request context.
It does not discover administrator credentials or choose a global current user.
"""

import re
import time
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlencode

from ai_grid_e2e.audit import AuditError, event, response_event
from ai_grid_e2e.errors import AgError, ContractError, HttpStatusError, TransportError
from ai_grid_e2e.responses import ApiResponse, safe_headers

PORTAL_MODELS_PATH = "/maas-portal/gen-ai/api/v1/aaa/models?sources=maas"
# The portal's Perses proxy (federation route /maas-portal/perses/api); only Loki reads.
PORTAL_PERSES_PREFIX = "/maas-portal"
_SEGMENT = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
PORTAL_USAGE_QUERY = re.compile(
    rf"/perses/api/proxy/projects/{_SEGMENT}/datasources/{_SEGMENT}/loki/api/v1/query(?:_range)?"
)


def portal_model_list(payload: Any) -> list[dict[str, Any]]:
    """Normalize the tenant UI's MaaS-only discovery response, retaining native fields."""
    if not isinstance(payload, list):
        raise AgError("Tenant API returned an invalid or incomplete model list.")
    result = []
    readiness = {"Running": True, "Stop": False, "Unknown": None}
    for item in payload:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("model_id"), str)
            or not item["model_id"].strip()
            or item.get("model_source_type") != "maas"
            or not isinstance(item.get("status"), str)
            or item["status"] not in readiness
            or not isinstance(item.get("endpoints", []), list)
            or any(not isinstance(url, str) for url in item.get("endpoints", []))
        ):
            raise AgError("Tenant API returned an invalid or incomplete model list.")
        endpoints = item.get("endpoints", [])
        result.append(
            {
                **item,
                "id": item["model_id"],
                "ready": readiness[item["status"]],
                "url": endpoints[0].removeprefix("external:") if endpoints else None,
                "owned_by": item.get("serving_runtime", ""),
            }
        )
    return result


@dataclass(frozen=True)
class SubscriptionView:
    name: str
    organization_id: str | None
    groups: tuple[str, ...]
    model_refs: tuple[dict[str, Any], ...]
    roles: tuple[str, ...]
    native: dict[str, Any] = field(repr=False)


def subscription_view(item: dict[str, Any]) -> SubscriptionView:
    """Normalize portal/API naming while retaining the complete native resource."""
    portal = "subscription_id_header" not in item
    return SubscriptionView(
        name=item["name" if portal else "subscription_id_header"],
        organization_id=(item.get("tokenMetadata") or {}).get("organizationId")
        if portal
        else item.get("organization_id"),
        groups=tuple(
            group["name"]
            for group in (item.get("owner") or {}).get("groups", [])
            if isinstance(group, dict) and isinstance(group.get("name"), str)
        ),
        model_refs=tuple(
            {
                **ref,
                "token_rate_limits": ref.get("tokenRateLimits" if portal else "token_rate_limits")
                or [],
            }
            for ref in item.get("modelRefs" if portal else "model_refs", [])
        ),
        roles=tuple(item.get("roles", [])),
        native=item,
    )


class TenantAuthenticationError(HttpStatusError):
    """Rejected identity or an authentication redirect, requiring a new sign-in."""

    category = "authentication_required"

    def __init__(
        self,
        message: str,
        *,
        service: str = "tenant",
        status_code: int = 401,
        product_code: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            message,
            service=service,
            status_code=status_code,
            product_code=product_code,
            headers=headers,
        )


class TenantAPI:
    """Only explicit user bearer credentials or an isolated portal cookie session."""

    def __init__(self, http: Any, origin: str, *, portal: bool = False) -> None:
        self.http = http
        self.origin = origin
        self.portal = portal
        self.base = origin + ("/maas-portal/maas/api/v1" if portal else "/maas-api/v1")
        self.identity: dict[str, Any] = {}

    def request_raw(self, method: str, path: str, body: Any = None) -> ApiResponse:
        portal_models = self.portal and path == "/models" and method == "GET"
        request_path = PORTAL_MODELS_PATH if portal_models else path
        event("tenant_request_start", method=method, path=request_path)
        response: Any = None
        started = time.monotonic()
        try:
            if self.portal:
                options = {"data": {"data": body}} if body is not None else {}
                response = self.http.fetch(
                    self.origin + PORTAL_MODELS_PATH if portal_models else self.base + path,
                    method=method,
                    max_redirects=0,
                    timeout=30000,
                    **options,
                )
                status = response.status
            else:
                response = self.http.request(method, self.base + path, json=body)
                status = response.status_code
            response_event("tenant_request", method=method, path=request_path, status=status)
            try:
                result, valid = response.json(), True
            except (ValueError, TypeError):
                result, valid = None, False
            if self.portal and valid:
                if isinstance(result, dict) and "data" in result:
                    result = result["data"]
                elif 200 <= status < 300:
                    raise ContractError("Tenant portal returned an invalid response envelope.")
            return ApiResponse(
                status,
                safe_headers(getattr(response, "headers", {})),
                result,
                time.monotonic() - started,
                valid,
            )
        except (AgError, AuditError):
            raise
        except Exception:
            # Browser/HTTP errors may contain URLs, headers or response bodies.
            message = (
                "Tenant request failed; response omitted. Check TLS, endpoint and user session."
            )
            if method not in ("GET", "HEAD"):
                message += (
                    " An operation may have completed; inspect current state before retrying."
                )
            raise TransportError(message) from None
        finally:
            # Long-lived browser sessions must not retain every identity/API response.
            if self.portal and response is not None:
                with suppress(Exception):
                    dispose = getattr(response, "dispose", None)
                    if dispose is not None:
                        dispose()

    def request(self, method: str, path: str, body: Any = None, *, optional: bool = False) -> Any:
        response = self.request_raw(method, path, body)
        if optional and response.status_code == 404:
            return None
        if not response.success:
            needs_login = response.status_code == 401 or (
                path in ("/whoami", "/me") and response.status_code in (302, 303, 307, 308)
            )
            error_type = TenantAuthenticationError if needs_login else HttpStatusError
            raise error_type(
                f"Tenant API {method} {path} returned HTTP {response.status_code}; "
                "response omitted."
                " Check user login, subscription access, and endpoint.",
                service="tenant",
                status_code=response.status_code,
                product_code=response.product_code,
                headers=response.headers,
            )
        if not response.valid_json:
            if response.status_code == 204:
                return None
            raise ContractError("Tenant API returned invalid JSON; response omitted.")
        return response.data

    def monitoring_get(self, path: str, params: dict[str, str] | None = None) -> Any:
        """Read usage logs through the portal's Perses proxy as the signed-in user.

        maas-api's Loki proxy behind it restricts every query to the caller's
        organization (and, for the user datasource, to the caller). Only Loki
        query/query_range reads are allowed; the response is Loki's own JSON.
        """
        if not self.portal:
            raise AgError("Tenant usage reads need a signed-in portal browser session.")
        if not PORTAL_USAGE_QUERY.fullmatch(path):
            raise AgError("Unsupported tenant usage operation.")
        url = self.origin + PORTAL_PERSES_PREFIX + path
        if params:
            url += "?" + urlencode(params)
        event("tenant_request_start", method="GET", path=PORTAL_PERSES_PREFIX + path)
        response: Any = None
        try:
            response = self.http.fetch(url, method="GET", max_redirects=0, timeout=30000)
            status = response.status
            response_event(
                "tenant_request", method="GET", path=PORTAL_PERSES_PREFIX + path, status=status
            )
            if status == 401:
                raise TenantAuthenticationError(
                    "Tenant usage read needs a signed-in session (HTTP 401); sign in again."
                )
            if not 200 <= status < 300:
                raise HttpStatusError(
                    f"Tenant usage read failed (HTTP {status}); check the user's organization "
                    "membership and the portal's usage datasource. Response omitted.",
                    service="tenant",
                    status_code=status,
                )
            try:
                return response.json()
            except (ValueError, TypeError):
                raise ContractError("Tenant usage read returned invalid JSON.") from None
        except (AgError, AuditError):
            raise
        except Exception:
            raise TransportError(
                "Tenant usage read failed; response omitted. Check TLS, endpoint and session."
            ) from None
        finally:
            if response is not None:
                with suppress(Exception):
                    dispose = getattr(response, "dispose", None)
                    if dispose is not None:
                        dispose()

    def authenticate(self) -> dict[str, Any]:
        identity = self.request("GET", "/whoami" if self.portal else "/me")
        if not isinstance(identity, dict) or not identity.get("sub"):
            raise AgError("The tenant endpoint did not verify an end-user SSO identity.")
        self.identity = identity
        return identity

    def models(self, name: str | None = None) -> list[dict[str, Any]]:
        """Models visible to this user; authorization and aggregation stay server-side."""
        result = self.request("GET", "/models")
        if self.portal:
            result = {"object": "list", "data": portal_model_list(result)}
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("data"), list)
            or any(
                not isinstance(item, dict)
                or not isinstance(item.get("id"), str)
                or not item["id"].strip()
                for item in result["data"]
            )
            or result.get("has_more")
        ):
            raise AgError("Tenant API returned an invalid or incomplete model list.")
        models: list[dict[str, Any]] = result["data"]
        if name is not None:
            models = [model for model in models if model["id"] == name]
            if not models:
                raise AgError("Model is not available to the signed-in user.")
        return models

    def keys(self) -> list[dict[str, Any]]:
        result = []
        for offset in range(0, 10000, 100):
            page = self.request(
                "POST", "/api-keys/search", {"pagination": {"limit": 100, "offset": offset}}
            )
            if (
                not isinstance(page, dict)
                or not isinstance(page.get("data"), list)
                or len(page["data"]) > 100
                or any(
                    not isinstance(k, dict) or not isinstance(k.get("id"), str) or not k["id"]
                    for k in page["data"]
                )
                or type(page.get("has_more", False)) is not bool
            ):
                raise AgError("Tenant API returned an invalid key inventory.")
            result.extend(page["data"])
            if not page.get("has_more"):
                return result
            if not page["data"]:
                break
        raise AgError("Key inventory did not converge; no changes made.")

    def subscriptions(
        self, name: str | None = None, *, administered: bool = False
    ) -> list[dict[str, Any]]:
        """Caller-visible inventory; administrative/owner filtering belongs to MaaS."""
        admin_portal = self.portal and administered
        result = self.request("GET", "/admin-subscriptions" if admin_portal else "/subscriptions")
        name_key = "name" if admin_portal else "subscription_id_header"
        refs_key = "modelRefs" if admin_portal else "model_refs"
        limits_key = "tokenRateLimits" if admin_portal else "token_rate_limits"
        if not isinstance(result, list) or any(
            not isinstance(item, dict)
            or not isinstance(item.get(name_key), str)
            or not item[name_key].strip()
            for item in result
        ):
            raise AgError("Tenant API returned an invalid or incomplete subscription list.")
        for item in result:
            refs, roles = item.get(refs_key, []), item.get("roles", [])
            if (
                not isinstance(roles, list)
                or any(not isinstance(role, str) for role in roles)
                or not isinstance(refs, list)
                or any(
                    not isinstance(ref, dict)
                    or not isinstance(ref.get("name"), str)
                    or not ref["name"].strip()
                    for ref in refs
                )
            ):
                raise AgError("Tenant API returned invalid subscription model/role metadata.")
            for ref in refs:
                limits = ref.get(limits_key, [])
                if limits is None:  # The portal serializes absent Go slices as null.
                    limits = []
                if not isinstance(limits, list) or any(
                    not isinstance(limit, dict)
                    or type(limit.get("limit")) is not int
                    or not isinstance(limit.get("window"), str)
                    or not limit["window"].strip()
                    for limit in limits
                ):
                    raise AgError("Tenant API returned invalid subscription token limits.")
        if administered and not self.portal:
            result = [item for item in result if "admin" in item.get("roles", [])]
        if name is not None:
            result = [item for item in result if item[name_key] == name]
            if not result:
                raise AgError("Subscription is not available to the signed-in user.")
        return result

    def key(self, key_id: str) -> Any:
        return self.request("GET", "/api-keys/" + quote(key_id, safe=""), optional=True)

    def subscription_views(
        self, name: str | None = None, *, administered: bool = False
    ) -> list[SubscriptionView]:
        return [
            subscription_view(item) for item in self.subscriptions(name, administered=administered)
        ]
