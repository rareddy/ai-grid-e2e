"""Offline checks for the 2026-11 ag follow-ups: realm errors and names, organization IdP
patches, the usage datasource default, model status columns and shell completion."""

import copy
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from ai_grid_e2e import cli, usage_cli
from ai_grid_e2e.catalog_cli import enum_label, print_catalog
from ai_grid_e2e.cli import main
from ai_grid_e2e.environment import Environment
from ai_grid_e2e.errors import AgError, ConfigError
from ai_grid_e2e.keycloak.inventory import get_realm, require_realm
from ai_grid_e2e.provider_resources import plan_patch
from tests.support.fakes import BASE
from tests.unit.test_directory_library import directory, install_cli  # noqa: F401
from tests.unit.test_resource_kinds import Catalog

# Realms -------------------------------------------------------------------------------


def test_missing_realm_names_similar_realms_without_writes(directory):  # noqa: F811
    server, kc, _, _ = directory
    require_realm(kc, "qe-example")
    for check in (require_realm, get_realm):
        with pytest.raises(AgError, match="realm 'qe.example' was not found.*qe-example"):
            check(kc, "qe.example")
    with pytest.raises(AgError, match="realm 'unrelated' was not found\\.$"):
        require_realm(kc, "unrelated")
    assert not server.writes


@pytest.mark.parametrize(
    "command",
    [
        ["list", "users", "--realm", "qe.example"],
        ["create", "user", "carol", "--realm", "qe.example"],
        ["create", "group", "ops", "--realm", "qe.example"],
    ],
)
def test_cli_reports_missing_realm_instead_of_http_404(
    directory,  # noqa: F811
    monkeypatch,
    tmp_path,
    capsys,
    command,
):
    server, _, _, _ = directory
    install_cli(directory, monkeypatch, tmp_path)
    assert main([*command, "--url", BASE]) == 1
    error = capsys.readouterr().err
    assert "Keycloak realm 'qe.example' was not found. Similar realms: qe-example." in error
    assert "HTTP 404" not in error
    assert not server.writes


def test_realm_table_shows_name_column_and_omits_unprojected_fields(
    directory,  # noqa: F811
    monkeypatch,
    tmp_path,
    capsys,
):
    install_cli(directory, monkeypatch, tmp_path)
    assert main(["list", "realms", "--url", BASE]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ["NAME", "ID", "ENABLED", "DISPLAY", "NAME"]
    assert lines[1].split() == ["qe-example", "realm-id", "True", "-"]
    assert "never-render" not in "\n".join(lines)


# Organization identity provider patches ---------------------------------------------

IDP = {
    "title": "qe-acme",
    "enabled": True,
    "config": {
        "clientId": "saas-broker",
        "clientSecretSecretName": "qe-acme-broker",
        "issuer": "https://kc.test/realms/qe-acme",
        "authorizationUrl": "https://kc.test/realms/qe-acme/auth",
        "tokenUrl": "https://kc.test/realms/qe-acme/token",
        "jwksUrl": "https://kc.test/realms/qe-acme/certs",
        "defaultScopes": "openid profile email",
        "validateSignature": True,
    },
}


def organization(identity=None):
    spec = {"domains": ["acme.test"]}
    if identity:
        spec["identityProvider"] = copy.deepcopy(identity)
    return {"id": "uuid-1", "metadata": {"name": "qe-acme", "version": 2}, "spec": spec}


def test_identity_provider_patch_merges_into_stored_idp():
    provider = Catalog({"Tenants": [organization(IDP)]})
    patch = {"spec": {"identityProvider": {"config": {"clientSecretSecretName": "qe-acme-v2"}}}}
    plan = plan_patch(provider, "Tenants", "qe-acme", patch)
    assert plan.mask == "spec.identityProvider" and not plan.disruptive
    saved = plan.updated["spec"]["identityProvider"]
    assert saved["config"]["clientSecretSecretName"] == "qe-acme-v2"
    assert saved["config"]["issuer"] == IDP["config"]["issuer"]
    assert plan.updated["spec"]["domains"] == ["acme.test"]


def test_identity_provider_can_be_added_with_create_defaults():
    provider = Catalog({"Tenants": [organization()]})
    added = copy.deepcopy(IDP)
    for key in ("title", "enabled"):
        added.pop(key)
    for key in ("defaultScopes", "validateSignature"):
        added["config"].pop(key)
    plan = plan_patch(provider, "Tenants", "qe-acme", {"spec": {"identityProvider": added}})
    assert plan.updated["spec"]["identityProvider"] == IDP


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        (None, "cannot be removed"),
        ({"config": {"issuer": "http://kc.test/realms/qe-acme"}}, "HTTPS"),
        ({"config": {"clientSecret": "value"}}, "never secret values"),
        ({"config": {"tokenUrl": None}}, "requires tokenUrl"),
    ],
)
def test_invalid_identity_provider_patches_are_refused_before_update(patch, message):
    provider = Catalog({"Tenants": [organization(IDP)]})
    with pytest.raises(AgError, match=message):
        plan_patch(provider, "Tenants", "qe-acme", {"spec": {"identityProvider": patch}})


# Usage datasource default -----------------------------------------------------------


def environment_file(tmp_path: Path, **provider) -> Path:
    path = tmp_path / "environment.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "apiVersion": "ai-grid.io/v1alpha1",
                "kind": "Config",
                "current-context": "local",
                "clusters": [{"name": "hub", "cluster": {"role": "hub", "kube-context": "hub"}}],
                "contexts": [
                    {"name": "local", "context": {"clusters": ["hub"], "provider": provider}}
                ],
            }
        )
    )
    return path


def test_usage_datasource_setting_is_validated(tmp_path):
    path = environment_file(tmp_path, **{"usage-datasource": "usage-logs-all"})
    assert Environment.load(path).provider["usage_datasource"] == "usage-logs-all"
    with pytest.raises(ConfigError, match="usage-datasource"):
        Environment.load(environment_file(tmp_path, **{"usage-datasource": " "}))


@pytest.mark.parametrize(
    ("flag", "expected"), [([], "usage-logs-all"), (["--datasource", "other"], "other")]
)
def test_usage_uses_configured_datasource_unless_flag_given(tmp_path, monkeypatch, flag, expected):
    path = environment_file(tmp_path, **{"usage-datasource": "usage-logs-all"})
    requested = []

    @contextmanager
    def connection(_):
        yield SimpleNamespace(base="https://cpa.test")

    def discover(_provider, datasource):
        requested.append(datasource)
        raise AgError("stop after discovery")

    monkeypatch.setattr(usage_cli, "provider_connection", connection)
    monkeypatch.setattr(usage_cli.Usage, "discover", discover)
    monkeypatch.setattr(
        usage_cli,
        "resolve_provider_target",
        lambda args: SimpleNamespace(state=SimpleNamespace(environment=Environment.load(path))),
    )
    args = cli.parser().parse_args(["get", "usage", "-e", str(path), *flag])
    with pytest.raises(AgError, match="stop after discovery"):
        usage_cli.usage_command(args)
    assert requested == [expected]


# Model status columns ---------------------------------------------------------------


def test_model_list_shows_state_maas_and_message(capsys):
    model = {
        "id": "qe-m1",
        "spec": {"model": {"uri": "hf://org/model"}},
        "status": {
            "phase": "PHASE_READY",
            "state": "MODEL_STATE_READY",
            "maas": "MODEL_MAAS_STATE_UNAVAILABLE",
            "message": "serving",
            "maasMessage": "no placed cluster serves qe-m1",
        },
    }
    print_catalog([model, {"id": "qe-m2", "spec": {}, "status": {}}], "Models", "text")
    header, first, second = capsys.readouterr().out.splitlines()
    assert header.split() == ["MODEL", "PHASE", "STATE", "MAAS", "ARTIFACT", "MESSAGE"]
    assert first.split()[:5] == ["qe-m1", "PHASE_READY", "READY", "UNAVAILABLE", "hf://org/model"]
    assert first.endswith("no placed cluster serves qe-m1")
    assert second.split() == ["qe-m2", "unknown", "-", "-", "-", "-"]
    assert enum_label("MODEL_STATE_UNSPECIFIED", "MODEL_STATE_") == "-"


# Shell completion -------------------------------------------------------------------


def test_completion_runs_before_audit_and_uses_the_full_parser(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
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


def test_explicit_argv_ignores_completion_environment(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("_ARGCOMPLETE", "1")
    monkeypatch.setattr(
        "argcomplete.autocomplete", lambda _: pytest.fail("completion must not run")
    )
    with pytest.raises(SystemExit):
        main(["--help"])
