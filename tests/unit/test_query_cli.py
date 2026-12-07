"""Browser-free API-key utility regressions.

Supports T-UI-03 (P0/Auto, RHAI-17180) and RT-05 (P1/Auto) transport setup.
Offline checks do not establish a UI journey, live inference or usage attribution.
"""

import json
import re
import ssl
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e import connections
from ai_grid_e2e.cli import main, parser


@pytest.fixture
def query_setup(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("QE_API_KEY", "private-inference-key")
    request = tmp_path / "chat.json"
    request.write_text(json.dumps({"messages": [{"role": "user", "content": "Hello"}]}))

    def forbidden(*args, **kwargs):
        pytest.fail("Inference must not sign in, use a browser/session, or invoke a cluster CLI")

    monkeypatch.setattr("ai_grid_e2e.tenant_auth.settings", forbidden)
    monkeypatch.setattr("ai_grid_e2e.tenant_auth.user_connection", forbidden)
    monkeypatch.setattr("subprocess.run", forbidden)
    monkeypatch.setattr("builtins.input", forbidden)
    return [
        "query",
        "smollm2-135m-instruct",
        "--api-key-env",
        "QE_API_KEY",
        "--request-file",
        str(request),
    ]


def install_http(monkeypatch, *, status=200, streaming=False):
    calls = []
    options = []

    def handle(request):
        calls.append(request)
        if streaming:
            return httpx.Response(
                status,
                headers={"content-type": "text/event-stream"},
                text='data: {"choices":[{"delta":{"content":"hello"}}]}\n\ndata: [DONE]\n\n',
            )
        return httpx.Response(status, json={"choices": [{"message": {"content": "hello"}}]})

    client = httpx.Client

    def factory(**kwargs):
        options.append(kwargs)
        return client(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(connections.httpx, "Client", factory)
    return calls, options


def configure_gateway(tmp_path):
    folder = tmp_path / ".config"
    folder.mkdir()
    path = folder / "ai-grid.yaml"
    path.write_text(
        "apiVersion: ai-grid.io/v1alpha1\nkind: Config\ncurrent-context: local\n"
        "contexts:\n- name: local\n  context:\n    clusters: [unconnected-cluster]\n"
        "    tenant:\n      url: https://grid.test\n"
        "      login-origin: https://keycloak.test\n"
        "      user-token-env: UNSET_SSO_TOKEN\n"
        "      identities:\n        default:\n          username: bob\n"
        "          password-env: UNSET_PASSWORD\n"
    )
    return path


@pytest.mark.parametrize("streaming", [False, True])
def test_default_gateway_query_uses_only_key_without_sign_in(
    query_setup, monkeypatch, tmp_path, capsys, streaming
):
    configure_gateway(tmp_path)
    calls, options = install_http(monkeypatch, streaming=streaming)
    assert main([*query_setup, *(["--stream"] if streaming else [])]) == 0
    assert len(calls) == 1
    assert str(calls[0].url) == "https://grid.test/v1/chat/completions"
    assert calls[0].headers["authorization"] == "Bearer private-inference-key"
    body = json.loads(calls[0].content)
    assert body["model"] == "smollm2-135m-instruct"
    assert body.get("stream", False) is streaming
    assert isinstance(options[0]["verify"], ssl.SSLContext)
    assert options[0]["follow_redirects"] is False
    assert options[0]["trust_env"] is False
    assert "hello" in capsys.readouterr().out


def test_url_override_and_private_key_file(query_setup, monkeypatch, tmp_path):
    configure_gateway(tmp_path)
    key_file = tmp_path / "key"
    key_file.write_text("private-key-from-file\n")
    key_file.chmod(0o600)
    query_setup[2:4] = ["--api-key-file", str(key_file)]
    calls, _ = install_http(monkeypatch)
    assert main([*query_setup, "--tenant-url", "https://other.test"]) == 0
    assert str(calls[0].url) == "https://other.test/v1/chat/completions"
    assert calls[0].headers["authorization"] == "Bearer private-key-from-file"


def test_missing_gateway_fails_without_login_or_prompt(query_setup, capsys):
    assert main(query_setup) == 1
    assert "Provide --tenant-url or tenant.url" in capsys.readouterr().err


def test_interactive_only_collects_missing_gateway(query_setup, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    prompts = []

    def url_input(prompt):
        prompts.append(prompt)
        print(prompt, end="")  # as the built-in input() does, to the current stdout
        return "https://grid.test"

    monkeypatch.setattr("builtins.input", url_input)
    calls, _ = install_http(monkeypatch)
    assert main([*query_setup, "-i"]) == 0
    assert prompts == ["Tenant gateway HTTPS URL: "]
    assert len(calls) == 1
    output = capsys.readouterr()
    json.loads(output.out)  # stdout is only the response; the prompt went to stderr
    assert "Tenant gateway HTTPS URL" in output.err


@pytest.mark.parametrize("status", [302, 401, 403, 429])
def test_api_denial_never_triggers_sign_in_or_retry(query_setup, monkeypatch, status):
    calls, _ = install_http(monkeypatch, status=status)
    assert main([*query_setup, "--tenant-url", "https://grid.test"]) == 1
    assert len(calls) == 1


def test_rate_limit_explanation_goes_to_stderr_without_success_json(
    query_setup, monkeypatch, capsys
):
    calls, _ = install_http(monkeypatch, status=429)
    assert main([*query_setup, "--tenant-url", "https://grid.test"]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "rate limit exceeded (HTTP 429)" in output.err
    assert "server did not identify which limit" in output.err
    assert "not retried" in output.err
    assert len(calls) == 1


def test_cross_origin_endpoint_rejected_before_sending_key(query_setup, monkeypatch):
    calls, _ = install_http(monkeypatch)
    assert (
        main(
            [
                *query_setup,
                "--tenant-url",
                "https://grid.test",
                "--endpoint",
                "https://untrusted.test/v1",
            ]
        )
        == 1
    )
    assert not calls


def test_insecure_requires_explicit_flag(query_setup, monkeypatch, capsys):
    _, options = install_http(monkeypatch)
    assert main([*query_setup, "--tenant-url", "https://grid.test", "--insecure"]) == 0
    assert options[0]["verify"] is False
    assert not capsys.readouterr().err


def test_configured_and_overridden_ca_without_identity_setup(query_setup, monkeypatch, tmp_path):
    path = configure_gateway(tmp_path)
    path.write_text(path.read_text() + "      certificate-authority: test-ca.pem\n")
    requested = []
    original_context = ssl.create_default_context

    def create_context(*, cafile):
        requested.append(cafile)
        return original_context()

    monkeypatch.setattr(connections.ssl, "create_default_context", create_context)
    install_http(monkeypatch)
    assert main(query_setup) == 0
    assert requested == [str((path.parent / "test-ca.pem").resolve())]
    assert main([*query_setup, "--tenant-ca-file", "override.pem"]) == 0
    assert requested[-1] == "override.pem"


@pytest.mark.parametrize("flag", ["--session", "--username", "--user-token-env", "--browser"])
def test_query_does_not_accept_browser_identity_options(query_setup, flag):
    with pytest.raises(SystemExit) as error:
        parser().parse_args([*query_setup, flag, "unused"])
    assert error.value.code == 2


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("missing-request", r"Request file .*missing\.json not found\."),
        ("bad-json", r"Request file .*chat\.json is not valid JSON \(line 1, column 2\)\."),
        ("missing-key", r"API-key file .*absent\.key not found\."),
        ("public-key", r"API-key file .*key must be a private regular file"),
        ("unset-env", r"Set the API-key environment variable QE_UNSET_KEY\."),
    ],
)
def test_input_errors_name_the_file_without_contents(
    query_setup, monkeypatch, tmp_path, capsys, change, message
):
    configure_gateway(tmp_path)
    install_http(monkeypatch)
    key = tmp_path / "key"
    key.write_text("private-key-from-file\n")
    key.chmod(0o644)
    if change == "missing-request":
        query_setup[5] = str(tmp_path / "missing.json")
    elif change == "bad-json":
        (tmp_path / "chat.json").write_text("{private-content")
    elif change == "missing-key":
        query_setup[2:4] = ["--api-key-file", str(tmp_path / "absent.key")]
    elif change == "public-key":
        query_setup[2:4] = ["--api-key-file", str(key)]
    else:
        query_setup[3] = "QE_UNSET_KEY"
    assert main(query_setup) == 1
    error = capsys.readouterr().err
    assert re.search(message, error)
    assert "private-" not in error


def test_example_request_is_a_valid_chat_body():
    body = json.loads((Path(__file__).parents[2] / "examples/hello.json").read_text())
    assert body["messages"][0]["role"] == "user"
