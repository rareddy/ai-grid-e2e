"""OpenAI chat transport with API-key auth, bounded SSE and no payload audit."""

import json
import re
import socket
import ssl
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlsplit

import httpx

from ai_grid_e2e.audit import event
from ai_grid_e2e.errors import AgError, HttpStatusError, TransportError, ValidationError
from ai_grid_e2e.responses import ApiResponse, error_code, safe_headers


def rate_limit_message(body: Any, headers: dict[str, str]) -> str:
    """Explain a 429 using fixed text; never echo arbitrary server content."""
    code = error_code(body)
    error = body.get("error", body) if isinstance(body, dict) else body
    message = error.get("message") if isinstance(error, dict) else error
    token_limit = code in {"token_rate_limit_exceeded", "token_limit_exceeded"} or (
        isinstance(message, str)
        and message.strip().lower().rstrip(".")
        in {"token rate limit exceeded", "token limit exceeded", "too many tokens"}
    )
    reason = (
        "The server reports a token rate limit."
        if token_limit
        else "The server did not identify which limit was exceeded; "
        "check subscription token/request limits and gateway capacity."
    )
    retry_after = headers.get("retry-after", "")
    retry = (
        f" Retry after {int(retry_after)} seconds."
        if re.fullmatch(r"[0-9]{1,9}", retry_after)
        else ""
    )
    return f"Inference rate limit exceeded (HTTP 429). {reason}{retry} Request not retried."


def build_chat_request(model: str, body: Any = None, *, stream: bool = False) -> dict[str, Any]:
    """Validate the convenience request without modifying the caller's document.

    Raw transport intentionally remains available for invalid-request probes.
    """
    if body is None:
        body = {"messages": [{"role": "user", "content": "Say hello."}]}
    if (
        not isinstance(body, dict)
        or not isinstance(body.get("messages"), list)
        or not body["messages"]
    ):
        raise ValidationError("Request requires a nonempty OpenAI messages array.")
    if "model" in body and body["model"] != model:
        raise ValidationError("Request model differs from selected model.")
    result = {**body, "model": model}
    if stream:
        result["stream"] = True
    if type(result.get("stream", False)) is not bool:
        raise ValidationError("stream must be a boolean.")
    return result


def transport_reason(error: httpx.HTTPError) -> str:
    """Classify nested failures without exposing exception strings or credentials."""
    causes: list[BaseException] = []
    cause: BaseException | None = error
    while cause is not None and len(causes) < 8 and all(cause is not c for c in causes):
        causes.append(cause)
        cause = cause.__cause__ or cause.__context__
    for cause in causes:
        if isinstance(cause, ssl.SSLCertVerificationError):
            if getattr(cause, "verify_code", None) == 62:
                return (
                    "TLS certificate hostname does not match the configured gateway. "
                    "Correct the gateway certificate/hostname; --insecure bypasses verification "
                    "for a test deployment only"
                )
            return (
                "TLS certificate verification failed. Check the gateway hostname/certificate "
                "and --tenant-ca-file; --insecure bypasses verification for a test deployment only"
            )
    if any(isinstance(c, socket.gaierror) for c in causes):
        return "DNS lookup failed; check the configured gateway hostname and network/VPN"
    if isinstance(error, httpx.TimeoutException):
        return "Inference timed out; the server may have processed the request"
    if isinstance(error, httpx.ConnectError):
        return "Inference connection failed; check gateway reachability and TLS configuration"
    if isinstance(error, httpx.ProtocolError):
        return "Inference HTTP protocol failed; the response may be incomplete"
    return "Inference transport failed; check gateway connectivity"


def endpoint_url(gateway: str, model_url: str) -> str:
    target, trusted = urlsplit(model_url), urlsplit(gateway)
    if (
        target.scheme != "https"
        or target.netloc != trusted.netloc
        or target.username
        or target.password
        or target.query
        or target.fragment
    ):
        raise AgError("Inference endpoint must use the configured tenant gateway origin.")
    base = model_url.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + ("/chat/completions" if base.endswith("/v1") else "/v1/chat/completions")


@contextmanager
def request_raw(
    http: httpx.Client, url: str, key: str, body: dict[str, Any]
) -> Iterator[httpx.Response]:
    """Open a raw streaming response; no status/business validation or automatic retry."""
    try:
        with http.stream(
            "POST",
            url,
            headers={"Authorization": "Bearer " + key},
            json=body,
            follow_redirects=False,
        ) as response:
            yield response
    except httpx.HTTPError as error:
        raise TransportError(
            f"{transport_reason(error)}; response omitted; request not retried."
        ) from None


def chat(
    http: httpx.Client,
    url: str,
    key: str,
    body: dict[str, Any],
    *,
    evidence: Callable[[ApiResponse], None] | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield one response or SSE JSON events. No retries: inference may be billed."""
    event("inference_request", streaming=body.get("stream", False))
    started = time.monotonic()
    try:
        with request_raw(http, url, key, body) as response:
            headers = safe_headers(response.headers)
            if evidence is not None:
                evidence(
                    ApiResponse(response.status_code, headers, None, time.monotonic() - started)
                )
            event("inference_response", status_code=response.status_code)
            if not response.is_success:
                raw = bytearray()
                for chunk in response.iter_bytes():
                    raw.extend(chunk)
                    if len(raw) > 65536:
                        raw.clear()
                        break
                try:
                    error_body = json.loads(raw)
                except ValueError:
                    error_body = raw.decode("utf-8", errors="replace")
                code = error_code(error_body)
                raise HttpStatusError(
                    rate_limit_message(error_body, headers)
                    if response.status_code == 429
                    else f"Inference failed (HTTP {response.status_code}); body omitted.",
                    service="inference",
                    status_code=response.status_code,
                    product_code=code,
                    headers=headers,
                )
            if not body.get("stream"):
                raw = bytearray()
                for chunk in response.iter_bytes():
                    raw.extend(chunk)
                    if len(raw) > 16 * 1024 * 1024:
                        raise AgError("Inference response exceeded 16 MiB.")
                value = json.loads(raw)
                if not isinstance(value, dict) or "choices" not in value or value.get("error"):
                    raise AgError("Invalid inference response contract.")
                yield value
                return
            if "text/event-stream" not in response.headers.get("content-type", ""):
                raise AgError("Streaming inference did not return SSE.")
            data: list[str] = []
            total = 0
            for line in response.iter_lines():
                total += len(line)
                if total > 16 * 1024 * 1024:
                    raise AgError("Streaming response exceeded 16 MiB.")
                if line.startswith("data:"):
                    data.append(line[5:].lstrip())
                elif not line and data:
                    payload = "\n".join(data)
                    data = []
                    if payload == "[DONE]":
                        return
                    value = json.loads(payload)
                    if not isinstance(value, dict) or value.get("error") or "choices" not in value:
                        raise AgError("Invalid streaming response contract.")
                    yield value
            raise AgError("Inference stream ended without [DONE]; response is incomplete.")
    except httpx.HTTPError as error:
        reason = transport_reason(error)
        event("inference_failure", category=type(error).__name__, reason=reason)
        raise AgError(f"{reason}; response omitted; request not retried.") from None
    except ValueError:
        event("inference_failure", category="invalid_json")
        raise AgError(
            "Inference request/response JSON is invalid; payload omitted; request not retried."
        ) from None
