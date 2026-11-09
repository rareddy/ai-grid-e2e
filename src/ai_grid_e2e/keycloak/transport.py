"""Authenticated Keycloak REST access with bounded requests and sanitized errors."""

import time
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from ai_grid_e2e.audit import event
from ai_grid_e2e.cluster_discovery import base_url as base_url
from ai_grid_e2e.errors import AgError, HttpStatusError, TransportError
from ai_grid_e2e.responses import safe_headers

# Deprecated compatibility export for existing callers; production uses AgError.
KeycloakError = AgError


def enc(value: str) -> str:
    return quote(value, safe="")


class Keycloak:
    def __init__(
        self,
        http: httpx.Client,
        *,
        token: str | None = None,
        username: str | None = None,
        password: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        auth_realm: str = "master",
    ) -> None:
        self.http = http
        self.base = str(http.base_url).rstrip("/")
        self._token = token
        self._expires = float("inf") if token else 0.0
        self._username = username
        self._password = password
        self._client_id = client_id
        self._client_secret = client_secret
        self._auth_realm = auth_realm

    def _login(self) -> None:
        if self._client_id and self._client_secret:
            form = {
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            }
        elif self._username and self._password:
            form = {
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": self._username,
                "password": self._password,
            }
        else:
            raise AgError("Supply an admin token, service account, or administrator credentials.")
        try:
            event("keycloak_auth_start", keycloak_url=self.base, auth_realm=self._auth_realm)
            response = self.http.post(
                f"/realms/{enc(self._auth_realm)}/protocol/openid-connect/token",
                data=form,
            )
            event("keycloak_auth_end", status_code=response.status_code)
            if not response.is_success:
                raise HttpStatusError(
                    f"Keycloak authentication failed (HTTP {response.status_code}).",
                    service="keycloak",
                    status_code=response.status_code,
                    headers=safe_headers(response.headers),
                )
            data = response.json()
            token = data["access_token"]
            if not isinstance(token, str) or not token:
                raise ValueError()
            self._token = token
            self._expires = time.monotonic() + max(1, int(data.get("expires_in", 60)) - 10)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            event("keycloak_auth_error")
            raise AgError(
                "Keycloak authentication failed; credentials and response omitted."
            ) from None

    def api(
        self,
        path: str,
        method: str = "GET",
        payload: Any = None,
        *,
        optional: bool = False,
    ) -> Any:
        if time.monotonic() >= self._expires:
            self._login()
        fields = {"keycloak_url": self.base, "method": method, "path": urlsplit(path).path}
        event("api_request", **fields)
        try:
            response = self.http.request(
                method,
                path,
                json=payload,
                headers={"Authorization": f"Bearer {self._token}"},
            )
        except httpx.HTTPError:
            event("api_error", **fields)
            raise TransportError(
                "Keycloak request failed; check connectivity and trusted CA certificates."
            ) from None
        event("api_response", **fields, status_code=response.status_code)
        if optional and response.status_code == 404:
            return None
        if not response.is_success:
            conflict = (
                " Existing configuration was not overwritten."
                if response.status_code == 409
                else ""
            )
            raise HttpStatusError(
                f"Keycloak {method} failed (HTTP {response.status_code}).{conflict}",
                service="keycloak",
                status_code=response.status_code,
                headers=safe_headers(response.headers),
            )
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            raise AgError("Keycloak returned an unexpected non-JSON response.") from None

    def all(self, path: str) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for offset in range(0, 100000, 100):
            separator = "&" if "?" in path else "?"
            batch = self.api(f"{path}{separator}first={offset}&max=100")
            if not isinstance(batch, list) or any(not isinstance(item, dict) for item in batch):
                raise AgError("Unexpected paginated Keycloak response.")
            result.extend(batch)
            if len(batch) < 100:
                return result
        raise AgError("Keycloak pagination limit reached; lookup is incomplete.")


class ReadOnlyKeycloak(Keycloak):
    """Reject writes in the subscription discovery exception before any request."""

    def api(
        self, path: str, method: str = "GET", payload: Any = None, *, optional: bool = False
    ) -> Any:
        if method != "GET" or payload is not None:
            raise AgError("Subscription directory discovery permits GET requests only.")
        return super().api(path, method, payload, optional=optional)
