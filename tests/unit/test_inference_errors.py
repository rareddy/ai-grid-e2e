"""Transport diagnosis regressions; no live requests or inference acceptance."""

import socket
import ssl

import httpx
import pytest

from ai_grid_e2e.errors import HttpStatusError
from ai_grid_e2e.inference import chat
from ai_grid_e2e.keycloak.transport import KeycloakError


@pytest.mark.parametrize(
    "body,headers,expected",
    [
        ("Too Many Requests", {}, "server did not identify which limit"),
        ("", {}, "server did not identify which limit"),
        ("Token rate limit exceeded\n", {}, "server reports a token rate limit"),
        (
            {"error": {"message": "Token limit exceeded."}},
            {},
            "server reports a token rate limit",
        ),
        (
            {"error": {"code": "token_rate_limit_exceeded", "message": "private details"}},
            {"retry-after": "30"},
            "token rate limit",
        ),
        ("private response containing private-key", {"retry-after": "private-key"}, "rate limit"),
    ],
)
def test_rate_limit_error_is_helpful_redacted_and_not_retried(body, headers, expected):
    calls = []

    def handle(request):
        calls.append(request)
        if isinstance(body, dict):
            return httpx.Response(429, json=body, headers=headers)
        return httpx.Response(429, text=body, headers=headers)

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(HttpStatusError) as error:
            list(chat(http, "https://grid.test/v1/chat/completions", "private-key", {}))
    message = str(error.value)
    assert expected in message
    assert "HTTP 429" in message
    assert "not retried" in message
    assert "private" not in message
    assert error.value.status_code == 429
    assert len(calls) == 1
    if headers.get("retry-after") == "30":
        assert "Retry after 30 seconds" in message
        assert error.value.product_code == "token_rate_limit_exceeded"


@pytest.mark.parametrize(
    "cause,expected",
    [
        (ssl.SSLCertVerificationError(1, "private certificate details"), "TLS certificate"),
        (socket.gaierror(-2, "private DNS details"), "DNS lookup failed"),
        (None, "connection failed"),
    ],
)
def test_connection_failure_explains_cause_without_leaking_transport_details(cause, expected):
    calls = []

    def fail(request):
        calls.append(request)
        raise httpx.ConnectError("private transport details", request=request) from cause

    with httpx.Client(transport=httpx.MockTransport(fail)) as http:
        with pytest.raises(KeycloakError) as error:
            list(chat(http, "https://grid.test/v1/chat/completions", "private-key", {}))
    assert expected in str(error.value)
    assert "not retried" in str(error.value)
    assert "private" not in str(error.value)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "failure,expected",
    [
        (httpx.ConnectTimeout("private timeout"), "timed out"),
        (httpx.ReadTimeout("private timeout"), "timed out"),
        (httpx.RemoteProtocolError("private protocol details"), "protocol failed"),
    ],
)
def test_other_transport_failures_remain_distinct_and_redacted(failure, expected):
    def fail(request):
        raise failure

    with httpx.Client(transport=httpx.MockTransport(fail)) as http:
        with pytest.raises(KeycloakError) as error:
            list(chat(http, "https://grid.test/v1/chat/completions", "private-key", {}))
    assert expected in str(error.value)
    assert "private" not in str(error.value)


def test_invalid_json_is_distinct_from_transport_failure():
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text="private non-json"))
    ) as http:
        with pytest.raises(KeycloakError) as error:
            list(chat(http, "https://grid.test/v1/chat/completions", "private-key", {}))
    assert "JSON" in str(error.value)
    assert "transport" not in str(error.value)
    assert "private" not in str(error.value)


def test_hostname_mismatch_is_identified_through_nested_http_errors():
    certificate = ssl.SSLCertVerificationError(1, "private hostname details")
    certificate.verify_code = 62
    intermediate = OSError("private details")
    intermediate.__cause__ = certificate

    def fail(request):
        raise httpx.ConnectError("private URL details", request=request) from intermediate

    with httpx.Client(transport=httpx.MockTransport(fail)) as http:
        with pytest.raises(KeycloakError, match="TLS certificate hostname does not match") as error:
            list(chat(http, "https://grid.test/v1/chat/completions", "private-key", {}))
    assert "--insecure" in str(error.value)
    assert "private" not in str(error.value)
