"""Offline CLI/resource-file contracts; no live resources or browser login."""

import io
import json
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
import yaml

from ai_grid_e2e import command_handlers, connections
from ai_grid_e2e.cli import main, parser
from ai_grid_e2e.cli_reference import commands
from ai_grid_e2e.errors import ValidationError
from ai_grid_e2e.resource_files import API_VERSION, document_arguments


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("builtins.input", Mock(side_effect=AssertionError("No automation prompts")))
    return tmp_path


def resource(kind="Realm", name="qe-company", *, metadata=None, spec=None):
    value = {
        "apiVersion": API_VERSION,
        "kind": kind,
        "metadata": {"name": name, **(metadata or {})},
    }
    if spec is not None:
        value["spec"] = spec
    return value


def resource_file(workspace, value, *, json_format=False):
    path = workspace / ("resource.json" if json_format else "resource.yaml")
    path.write_text(json.dumps(value) if json_format else yaml.safe_dump(value))
    return str(path)


def test_per_command_json_options_are_removed_and_reads_remain_readonly():
    for command in commands(parser()):
        options = {s for a in command.parser._actions for s in a.option_strings}
        assert not {"--payload", "--input-schema"} & options
        if command.path[:1] in (("get",), ("list",)):
            assert not {"--apply", "--allow-unmanaged"} & options
            assert not any(flag.startswith("--confirm-") for flag in options)
        if command.path in (("login",), ("logout",), ("query",), ("get", "usage")) or command.path[
            :1
        ] == ("list",):
            assert "-f" not in options


def test_key_file_overwrite_is_execution_option_outside_manifest(workspace):
    path = resource_file(
        workspace, resource("APIKey", "alice-inference", spec={"subscription": "acme-standard"})
    )
    root = parser()
    args = root.parse_args(
        document_arguments(
            root,
            [
                "create",
                "-f",
                path,
                "--secret-file",
                ".secrets/alice.key",
                "--overwrite-secret-file",
                "--dry-run",
            ],
        )
    )
    assert args.name == "alice-inference" and args.subscription == "acme-standard"
    assert args.overwrite_secret_file is True and args.dry_run


def test_organization_help_is_provider_only_and_patch_confirm_is_cluster_only():
    for command in commands(parser()):
        options = {s for a in command.parser._actions for s in a.option_strings}
        if command.path in (("get", "organization"), ("list", "organizations")):
            assert "--session" not in options and "--tenant-url" not in options
            assert "model" not in command.parser.format_help().lower()
        if command.path[:1] == ("patch",) and command.path[-1] != "cluster":
            assert "--confirm-cluster" not in options and "--confirm-user" not in options


@pytest.mark.parametrize("json_format", [False, True])
def test_file_and_stdin_select_existing_command_without_output_wrappers(
    workspace, monkeypatch, capsys, json_format
):
    value = resource("Group", "research", metadata={"realm": "qe-company"})
    path = resource_file(workspace, value, json_format=json_format)

    def invoke(args):
        assert args.verb == "create" and args.kind == "group"
        assert args.realm == "qe-company" and args.name == "research"
        assert args.dry_run and not args.apply and args.output == "json"
        print(json.dumps({"status": "preview"}))

    monkeypatch.setattr(command_handlers, "invoke", invoke)
    assert main(["create", "-f", path, "--dry-run", "-o", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "preview"}
    monkeypatch.setattr("sys.stdin", io.StringIO(yaml.safe_dump(value)))
    assert main(["create", "group", "--filename=-", "--dry-run", "-o", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "preview"}


@pytest.mark.parametrize(
    "value",
    [
        [],
        None,
        {},
        {"apiVersion": API_VERSION, "kind": []},
        resource(spec={"apply": True}),
        resource(spec={"confirmRealm": "qe-company"}),
        resource(spec={"tenantUrl": "https://private.test"}),
        resource(metadata={"session": "someone-else"}),
        resource("User", metadata={"realm": "qe-company"}, spec={"groups": False}),
        resource("Model", spec={"uri": "hf://repo/model", "targetClusters": "not-array"}),
        resource(
            "Model", spec={"uri": "hf://repo/model", "targetClusters": ["inf"], "replicas": True}
        ),
    ],
)
def test_invalid_documents_fail_before_dispatch(workspace, value, monkeypatch, capsys):
    invoked = Mock(side_effect=AssertionError("No dispatch"))
    monkeypatch.setattr(command_handlers, "invoke", invoked)
    assert main(["deploy", "-f", resource_file(workspace, value)]) == 1
    assert not capsys.readouterr().out
    invoked.assert_not_called()


@pytest.mark.parametrize(
    "raw",
    [
        "apiVersion: ai-grid.io/v1alpha1\nkind: Realm\nmetadata: {name: one, name: two}",
        "apiVersion: ai-grid.io/v1alpha1\nkind: Realm\n"
        "metadata: &meta {name: qe-company}\nspec: *meta",
        "apiVersion: ai-grid.io/v1alpha1\nkind: Realm\nmetadata: {name: qe-one}\n---\nkind: Realm",
        "{secret:broken",
    ],
)
def test_malformed_documents_are_sanitized(workspace, raw, capsys):
    path = workspace / "invalid.yaml"
    path.write_text(raw)
    assert main(["create", "-f", str(path)]) == 1
    out = capsys.readouterr()
    assert not out.out and raw not in out.err


@pytest.mark.parametrize(
    "argv",
    [
        ["create", "user"],
        ["list"],
        ["query"],
        ["login"],
        ["create", "realm", "other-name"],
        ["create", "--url", "https://keycloak.test", "--name", "other"],
    ],
)
def test_kind_conflicts_and_unsupported_uses_are_rejected(workspace, argv):
    root = parser()
    with pytest.raises(ValidationError):
        document_arguments(root, [*argv, "-f", resource_file(workspace, resource())])


def test_resource_flags_cannot_override_document_even_with_short_forms(workspace):
    filename = resource_file(
        workspace, resource("Group", "research", metadata={"realm": "qe-company"})
    )
    with pytest.raises(ValidationError):
        document_arguments(parser(), ["create", "-f", filename, "--realm=other"])


def test_lifecycle_spec_is_ignored_for_exact_reads_removal_and_patch(workspace):
    filename = resource_file(
        workspace,
        resource(
            "Subscription",
            "qe-standard",
            metadata={"organization": "qe-company"},
            spec={
                "groups": ["research"],
                "models": ["qe-model"],
                "tokenLimit": 1000,
                "window": "1m",
            },
        ),
    )
    for verb in ("get", "remove", "patch"):
        extra = ["-p", '{"spec":{"priority":2}}'] if verb == "patch" else []
        root = parser()
        args = root.parse_args(document_arguments(root, [verb, "-f", filename, *extra]))
        assert args.name == "qe-standard"
        if verb == "remove":
            assert (
                args.organization == "qe-company"
                and not args.apply
                and args.confirm_subscription is None
            )
        if verb == "patch":
            assert json.loads(args.patch) == {"spec": {"priority": 2}}


def test_execution_and_consent_are_explicit_flags(workspace):
    filename = resource_file(workspace, resource())
    root = parser()
    args = root.parse_args(
        document_arguments(
            root, ["remove", "-f", filename, "--apply", "--confirm-realm", "qe-company"]
        )
    )
    assert args.apply and args.confirm_realm == "qe-company"
    root = parser()
    with pytest.raises(SystemExit):
        root.parse_args(
            document_arguments(root, ["remove", "-f", filename, "--apply", "--dry-run"])
        )


def test_subscription_document_allows_explicit_directory_discovery(workspace):
    root = parser()
    filename = resource_file(
        workspace,
        resource(
            "Subscription",
            "acme-standard",
            metadata={"organization": "acme-corp"},
            spec={"groups": ["research"], "models": ["smollm2-135m"]},
        ),
    )
    for flags in ([], ["--groups-from-keycloak"]):
        args = root.parse_args(document_arguments(root, ["create", "-f", filename, *flags]))
        assert args.group == ["research"] and args.organization == "acme-corp"
        assert args.groups_from_keycloak is bool(flags)


def test_document_cannot_turn_name_into_execution_flag(workspace):
    root = parser()
    filename = resource_file(workspace, resource(name="--apply"))
    args = root.parse_args(document_arguments(root, ["create", "-f", filename]))
    assert args.name == "--apply" and not args.apply


def test_empty_user_groups_are_an_explicit_no_groups_choice(workspace):
    root = parser()
    value = resource("User", "bob", metadata={"realm": "qe-company"}, spec={"groups": []})
    args = root.parse_args(
        document_arguments(root, ["create", "-f", resource_file(workspace, value)])
    )
    assert args.no_groups and not args.group


def test_file_contents_and_secrets_are_absent_from_audit(workspace, monkeypatch):
    value = resource(
        "User",
        "bob",
        metadata={"realm": "qe-company"},
        spec={"email": "private@example.test", "passwordEnv": "QE_BOB_PASSWORD"},
    )
    monkeypatch.setenv("QE_BOB_PASSWORD", "private-password")
    monkeypatch.setattr(command_handlers, "invoke", lambda args: None)
    assert main(["create", "-f", resource_file(workspace, value), "--dry-run"]) == 0
    audit = "".join(p.read_text() for p in Path(".logs").glob("*.log"))
    assert "resource_file_loaded" in audit and "sha256" in audit
    assert "private@example.test" not in audit and "private-password" not in audit


@pytest.mark.parametrize("status", [200, 403, 429])
def test_inference_keeps_native_request_and_safe_diagnostics(
    workspace, monkeypatch, capsys, status
):
    monkeypatch.setenv("QE_KEY", "private-api-key")
    request_file = workspace / "chat.json"
    request_file.write_text(
        json.dumps({"messages": [{"role": "user", "content": "private-prompt"}]})
    )
    client = httpx.Client
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(
            status,
            headers={"retry-after": "5", "set-cookie": "private-cookie"},
            json={"choices": []}
            if status == 200
            else {"error": {"code": "quota", "message": "private-body"}},
        )

    monkeypatch.setattr(
        connections.httpx,
        "Client",
        lambda **kw: client(transport=httpx.MockTransport(handle), **kw),
    )
    result = main(
        [
            "query",
            "qe-model",
            "--tenant-url",
            "https://grid.test",
            "--api-key-env",
            "QE_KEY",
            "--request-file",
            str(request_file),
            "-v",
        ]
    )
    assert result == (0 if status == 200 else 1)
    captured = capsys.readouterr()
    if status == 200:
        assert json.loads(captured.out) == {"choices": []}
    else:
        assert not captured.out
    assert f'"status_code": {status}' in captured.err and len(calls) == 1
    assert json.loads(calls[0].content)["model"] == "qe-model"
    for secret in ("private-api-key", "private-prompt", "private-body", "private-cookie"):
        assert secret not in captured.out + captured.err


@pytest.mark.parametrize("groups", [None, False, "", {}])
def test_only_an_empty_array_means_no_user_groups(workspace, groups):
    value = resource("User", "bob", metadata={"realm": "qe-company"}, spec={"groups": groups})
    with pytest.raises(ValidationError):
        document_arguments(parser(), ["create", "-f", resource_file(workspace, value)])
