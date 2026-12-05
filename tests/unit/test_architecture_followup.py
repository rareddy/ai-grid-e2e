"""Offline architecture contracts; these do not establish live product acceptance."""

import argparse
import json
from dataclasses import FrozenInstanceError
from unittest.mock import Mock

import pytest

from ai_grid_e2e import browser_login, directory_cli, mutations, provider_cli
from ai_grid_e2e.audit import AuditError
from ai_grid_e2e.cli import parser
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.errors import AgError


@pytest.mark.parametrize("directory_first", [True, False])
def test_provider_and_directory_resolution_order_cannot_rewrite_parser_input(
    tmp_path, monkeypatch, directory_first, listed_contexts
):
    monkeypatch.chdir(tmp_path)
    environment = tmp_path / "environment.yaml"
    environment.write_text(
        "apiVersion: ai-grid.io/v1alpha1\nkind: Config\ncurrent-context: grid\n"
        "contexts: [{name: grid, context: {clusters: [directory-host, provider-host]}}]\n"
    )
    raw = parser().parse_args(
        [
            "create",
            "subscription",
            "acme-standard",
            "-e",
            str(environment),
            "--organization",
            "acme-corp",
            "--context",
            "directory-host",
            "--url",
            "https://login.acme.corp",
            "--provider-context",
            "provider-host",
            "--provider-url",
            "https://provider.acme.corp",
        ]
    )
    before = vars(raw).copy()
    selected = invocation(raw)

    def directory():
        directory_cli.resolve_target(selected)

    def provider():
        provider_cli.resolve_provider_target(selected, directory_selection=True)

    for resolve in (directory, provider) if directory_first else (provider, directory):
        resolve()
    assert selected.state.provider_target.context == "provider-host"
    assert selected.state.directory_target.context == "directory-host"
    assert "provider-host" in selected.replay_flags("provider")
    assert "directory-host" in selected.replay_flags("directory")
    assert "https://login.acme.corp" in selected.replay_flags("directory")
    assert vars(raw) == before


def test_invocation_has_read_only_options_and_isolated_replacements():
    raw = argparse.Namespace(name="alice", groups=["research"])
    selected = invocation(raw)
    raw.groups.append("unrelated")
    assert selected.groups == ("research",)
    with pytest.raises(FrozenInstanceError):
        selected.name = "bob"
    with pytest.raises(TypeError):
        selected.options["name"] = "bob"
    revised = selected.with_options(name="bob")
    assert selected.name == "alice" and revised.name == "bob"
    assert revised.state is selected.state


@pytest.mark.parametrize(
    "interactive,dry_run,apply",
    [
        (False, False, False),
        (True, True, False),
        (True, True, True),
    ],
)
def test_preview_and_dry_run_never_prompt_or_apply(interactive, dry_run, apply, capsys):
    args = argparse.Namespace(
        verb="create", interactive=interactive, dry_run=dry_run, apply=apply, output="json"
    )
    operation = Mock()
    reader = Mock(side_effect=AssertionError("No prompt for previews"))
    mutations.run_mutation(
        args,
        {"status": "preview"},
        apply=operation,
        render=emit,
        resource="realm",
        name="acme-corp",
        replay_arguments=lambda execute: ["create", "realm", "acme-corp", "--dry-run"],
        confirmation=mutations.Confirmation("realm", "acme-corp", None),
        reader=reader,
    )
    operation.assert_not_called()
    reader.assert_not_called()
    assert json.loads(capsys.readouterr().out) == preview("realm")


def preview(kind, **fields):
    return {
        "kind": kind,
        "name": "acme-corp",
        "result": "preview",
        "changed": True,
        "dry_run": True,
        "status": "preview",
        **fields,
    }


def emit(value, output):
    print(json.dumps(value))


@pytest.mark.parametrize("resource", ["organization", "api-key", "cluster", "realm"])
@pytest.mark.parametrize("supplied", [None, "wrong", "acme-corp"])
def test_all_destructive_consent_uses_one_audited_exact_match(
    monkeypatch, resource, supplied, capsys
):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    audit = Mock()
    monkeypatch.setattr(mutations, "event", audit)
    args = argparse.Namespace(
        verb="remove", interactive=False, dry_run=False, apply=True, output="json"
    )
    operation = Mock(return_value={"status": "removed"})
    reader = Mock(side_effect=AssertionError("An attached terminal must not enable prompting"))

    def run():
        mutations.run_mutation(
            args,
            {"status": "preview"},
            apply=operation,
            render=emit,
            resource=resource,
            name="acme-corp",
            reader=reader,
            confirmation=mutations.Confirmation(resource, "acme-corp", supplied),
            replay_arguments=lambda execute: ["remove", resource, "acme-corp", "--apply"],
        )

    if supplied == "acme-corp":
        run()
        operation.assert_called_once()
        assert json.loads(capsys.readouterr().out) == {
            **preview(resource, status="removed"),
            "result": "removed",
            "dry_run": False,
        }
    else:
        with pytest.raises(AgError, match="confirmation"):
            run()
        operation.assert_not_called()
        assert capsys.readouterr().out == ""
    consent = next(call for call in audit.call_args_list if call.args[0] == "deletion_confirmation")
    assert consent.kwargs["accepted"] == (supplied == "acme-corp")
    reader.assert_not_called()


def test_confirmation_audit_failure_stops_the_operation(monkeypatch):
    def audit(name, **fields):
        if name == "deletion_confirmation":
            raise AuditError("offline failure")

    monkeypatch.setattr(mutations, "event", audit)
    operation = Mock()
    with pytest.raises(AuditError):
        mutations.run_mutation(
            argparse.Namespace(
                verb="remove", interactive=False, dry_run=False, apply=True, output="json"
            ),
            {"status": "preview"},
            apply=operation,
            render=emit,
            resource="organization",
            name="acme-corp",
            confirmation=mutations.Confirmation("organization", "acme-corp", "acme-corp"),
            replay_arguments=lambda execute: [],
        )
    operation.assert_not_called()


def test_interactive_decline_emits_one_json_preview(monkeypatch, capsys):
    operation = Mock()
    mutations.run_mutation(
        argparse.Namespace(
            verb="create", interactive=True, dry_run=False, apply=False, output="json"
        ),
        {"status": "preview"},
        apply=operation,
        render=emit,
        resource="realm",
        name="acme-corp",
        reader=lambda _: "n",
        replay_arguments=lambda execute: [],
    )
    assert json.loads(capsys.readouterr().out) == preview("realm")
    operation.assert_not_called()


@pytest.mark.parametrize("automatic", [True, False])
def test_shared_sign_in_navigates_then_verifies_the_identity(monkeypatch, automatic):
    order = []
    api = Mock(origin="https://portal.acme.corp")
    monkeypatch.setattr(browser_login, "navigate_login", lambda *a, **kw: order.append("navigate"))
    monkeypatch.setattr(
        browser_login, "automatic_login", lambda *a, **kw: order.append("automatic")
    )
    monkeypatch.setattr(browser_login, "wait_for_login", lambda *a, **kw: order.append("manual"))
    browser_login.sign_in(
        Mock(), api, credentials={"username": "alice"} if automatic else None, timeout=15
    )
    assert order == ["navigate", "automatic" if automatic else "manual"]


def test_shared_launch_closes_partial_browser_on_failure():
    runtime = Mock()
    browser = runtime.chromium.launch.return_value
    browser.new_context.side_effect = RuntimeError("sensitive backend details")
    with pytest.raises(AgError, match="Cannot launch") as error:
        browser_login.launch_browser(
            runtime, "https://portal.acme.corp", headless=True, channel="chrome", insecure=False
        )
    assert "sensitive" not in str(error.value)
    browser.close.assert_called_once()


def test_changed_identity_selection_drops_only_cached_tenant_target():
    from ai_grid_e2e.provider_access import ProviderTarget

    selected = invocation(argparse.Namespace(username="alice", session="acme-alice"))
    selected.state.provider_target = ProviderTarget(
        None, "https://provider.acme.corp", "console", "console", "TOKEN"
    )
    selected.state.tenant_target = {"username": "alice", "session": "acme-alice"}
    revised = selected.with_options(username="bob", session="acme-bob")
    assert revised.username == "bob" and selected.username == "alice"
    assert revised.state.provider_target is selected.state.provider_target
    assert revised.state.tenant_target is None
    assert "alice" not in repr(selected)


def test_partial_launch_cleanup_error_cannot_expose_browser_details():
    runtime = Mock()
    browser = runtime.chromium.launch.return_value
    browser.new_context.side_effect = RuntimeError("private endpoint")
    browser.close.side_effect = RuntimeError("private browser secret")
    with pytest.raises(AgError, match="Cannot launch") as error:
        browser_login.launch_browser(
            runtime, "https://portal.acme.corp", headless=True, channel="chrome", insecure=False
        )
    assert "private" not in str(error.value)


def test_tenant_resolution_is_cached_for_one_immutable_invocation(monkeypatch, tmp_path):
    from ai_grid_e2e import tenant_auth

    monkeypatch.chdir(tmp_path)
    args = invocation(
        parser().parse_args(
            [
                "login",
                "--tenant-url",
                "https://portal.acme.corp",
                "--username",
                "alice",
                "--password-env",
                "ACME_ALICE_PASSWORD",
                "--login-origin",
                "https://login.acme.corp",
            ]
        )
    )
    resolver = Mock(wraps=tenant_auth.resolve_tenant)
    monkeypatch.setattr(tenant_auth, "resolve_tenant", resolver)
    first = tenant_auth.settings(args)
    assert tenant_auth.settings(args) is first
    resolver.assert_called_once()


def test_replay_reads_resolved_targets_without_attribute_fallthrough(monkeypatch):
    from ai_grid_e2e.command_context import Invocation
    from ai_grid_e2e.directory_access import DirectoryTarget
    from ai_grid_e2e.provider_access import ProviderTarget

    selected = invocation(argparse.Namespace(context="original-host", url="https://original.test"))
    selected.state.directory_target = DirectoryTarget(
        context="directory-host", url="https://directory.test", namespace="directory"
    )
    selected.state.provider_target = ProviderTarget(
        context="provider-host",
        url="https://provider.test",
        namespace="provider",
        route="console",
        token_env="PROVIDER_TOKEN",
    )

    def forbidden(self, name):
        raise AssertionError("Replay must read typed targets explicitly: " + name)

    monkeypatch.setattr(Invocation, "__getattr__", forbidden)
    provider = selected.replay_flags("provider")
    directory = selected.replay_flags("directory")
    assert "provider-host" in provider and "directory-host" not in provider
    assert "directory-host" in directory and "provider-host" not in directory
    assert "original-host" not in directory
    assert selected.options["context"] == "original-host"
