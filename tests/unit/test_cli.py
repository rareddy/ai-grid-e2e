import base64
import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from ai_grid_e2e import cluster_discovery
from ai_grid_e2e.cli import collect, credentials, main, parser
from ai_grid_e2e.cluster_discovery import ClusterAccess
from ai_grid_e2e.keycloak import discovery
from ai_grid_e2e.keycloak.transport import Keycloak, KeycloakError

HUB = ClusterAccess("hub", "hub")


@pytest.fixture(autouse=True)
def isolated_local_environment(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)


def test_ci_requires_target_and_never_prompts(capsys: pytest.CaptureFixture[str]) -> None:
    with patch("builtins.input", side_effect=AssertionError("Must not prompt")):
        assert main(["create", "realm", "qe-example"]) == 1
    assert "hosting context or URL" in capsys.readouterr().err


def test_interactive_asks_only_missing_inputs() -> None:
    args = parser().parse_args(
        [
            "create",
            "realm",
            "--interactive",
            "--context",
            "hub",
            "--dry-run",
        ]
    )
    with (
        patch("sys.stdin.isatty", return_value=True),
        patch("builtins.input", return_value="qe-example") as prompt,
    ):
        options = collect(args)
    assert options.name == "qe-example"
    assert prompt.call_count == 1


def test_token_auth_does_not_read_bootstrap_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "private-token")
    args = parser().parse_args(["create", "realm", "qe-example", "--context", "hub"])
    with patch.object(
        discovery, "bootstrap_credentials", side_effect=AssertionError("Unneeded read")
    ):
        assert credentials(args) == {"token": "private-token"}


def test_discovery_uses_hosting_context_and_preserves_path() -> None:
    route = {"spec": {"host": "keycloak.test", "path": "/auth", "tls": {"termination": "edge"}}}
    with (
        patch.object(cluster_discovery, "oc", return_value="false"),
        patch.object(cluster_discovery, "get", return_value=route) as get,
    ):
        assert discovery.discover_url(HUB, "maas-db", "keycloak") == "https://keycloak.test/auth"
    get.assert_called_once_with(HUB, "maas-db", "route", "keycloak")


def test_bootstrap_credentials_are_decoded_only_in_memory() -> None:
    data = {
        key: base64.b64encode(value.encode()).decode()
        for key, value in {
            "KC_BOOTSTRAP_ADMIN_USERNAME": "admin",
            "KC_BOOTSTRAP_ADMIN_PASSWORD": "private-password",
        }.items()
    }
    with patch.object(discovery, "get", return_value={"data": data}):
        assert discovery.bootstrap_credentials("hub", "maas-db", "keycloak-secrets") == (
            "admin",
            "private-password",
        )


def test_startup_warning_is_read_only() -> None:
    deployment = {
        "spec": {
            "template": {
                "spec": {
                    "containers": [
                        {
                            "args": [
                                "kc.sh import --override true; exec kc.sh start",
                            ]
                        }
                    ]
                }
            }
        }
    }
    with patch.object(discovery, "get", return_value=deployment):
        assert "replaced on restart" in str(discovery.startup_warning("hub", "maas-db", "keycloak"))


@pytest.mark.parametrize("status", [302, 401, 409, 500])
def test_transport_suppresses_sensitive_error_response(status: int) -> None:
    with httpx.Client(
        base_url="https://keycloak.test",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(status, text="private-password-and-token"),
        ),
    ) as http:
        with pytest.raises(KeycloakError) as caught:
            Keycloak(http, token="token").api("/admin/realms")
    assert "private-password-and-token" not in str(caught.value)


def test_service_account_authentication() -> None:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/token"):
            assert b"grant_type=client_credentials" in request.content
            return httpx.Response(200, json={"access_token": "short-token", "expires_in": 60})
        assert request.headers["Authorization"] == "Bearer short-token"
        return httpx.Response(200, json={"realm": "example"})

    with httpx.Client(
        base_url="https://keycloak.test", transport=httpx.MockTransport(handler)
    ) as http:
        kc = Keycloak(http, client_id="ci", client_secret="private-secret")
        assert kc.api("/admin/realms/example")["realm"] == "example"
    assert len(requests) == 2


def test_mismatching_explicit_url_prevents_credential_reads(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, listed_contexts: None
) -> None:
    environment = tmp_path / "environment.yaml"
    environment.write_text(
        "apiVersion: ai-grid.io/v1alpha1\nkind: Config\ncurrent-context: grid\n"
        "contexts: [{name: grid, context: {clusters: [hub]}}]\n"
    )
    with (
        patch.object(discovery, "discover_url", return_value="https://expected.test"),
        patch(
            "ai_grid_e2e.directory_cli.credentials",
            side_effect=AssertionError("Must not read secrets"),
        ),
    ):
        assert (
            main(
                ["create", "realm", "qe-example", "-e", str(environment), "--context", "hub"]
                + ["--url", "https://wrong.test"]
            )
            == 1
        )
    assert "differs" in capsys.readouterr().err


def test_preview_cli_performs_only_gets(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "private-token")
    client_class = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        return httpx.Response(404)

    def client(**kwargs):
        return client_class(**kwargs, transport=httpx.MockTransport(handler))

    with patch("ai_grid_e2e.connections.httpx.Client", side_effect=client):
        assert (
            main(["create", "realm", "qe-example", "--url", "https://keycloak.test", "-o", "json"])
            == 0
        )
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["status"] == "preview"
    assert "private-token" not in captured.out + captured.err


@pytest.mark.parametrize("apply", [False, True])
def test_remove_cli_json_and_missing_realm_are_read_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], apply: bool
) -> None:
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "private-token")
    client_class = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        return httpx.Response(404)

    def client(**kwargs):
        return client_class(**kwargs, transport=httpx.MockTransport(handler))

    args = ["remove", "realm", "qe-example", "--url", "https://keycloak.test", "-o", "json"]
    if apply:
        args.append("--apply")
    with patch("ai_grid_e2e.connections.httpx.Client", side_effect=client):
        assert main(args) == 1
        captured = capsys.readouterr()
        assert captured.out == ""
        assert 'realm "qe-example" not found' in captured.err
        assert main([*args, "--ignore-not-found"]) == 0
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["result"] == "not-found" and result["changed"] is False
    assert result["actions"] == []
    assert result["operation"] == "remove"
    assert "private-token" not in captured.out + captured.err


def test_remove_interactive_only_collects_missing_name() -> None:
    args = parser().parse_args(["remove", "realm", "--interactive"])
    with (
        patch("sys.stdin.isatty", return_value=True),
        patch("builtins.input", return_value="qe-example") as prompt,
    ):
        assert collect(args).name == "qe-example"
    assert prompt.call_count == 1


@pytest.mark.parametrize("flag", ["--trust-email", "--no-trust-email", "--admin-secret"])
def test_organization_rejects_direct_keycloak_administration_options(flag):
    with pytest.raises(SystemExit):
        parser().parse_args(["create", "organization", "qe-example", flag])


def test_completion_runs_before_audit_and_uses_the_full_parser(monkeypatch, tmp_path):
    monkeypatch.setenv("_ARGCOMPLETE", "1")
    seen = []

    def autocomplete(parser):
        seen.append(parser)
        raise SystemExit(0)

    monkeypatch.setattr("argcomplete.autocomplete", autocomplete)
    with pytest.raises(SystemExit):
        main()
    assert seen and seen[0].prog == "ag"
    assert not (tmp_path / ".logs").exists()


def test_explicit_argv_ignores_completion_environment(monkeypatch):
    monkeypatch.setenv("_ARGCOMPLETE", "1")
    monkeypatch.setattr(
        "argcomplete.autocomplete", lambda _: pytest.fail("completion must not run")
    )
    with pytest.raises(SystemExit):
        main(["--help"])
