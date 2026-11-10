"""CPA-GIT-13/RHAI-19925 (P0/Partial): reference-IdP setup safety, not live acceptance."""

import json
import os
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest

from ai_grid_e2e.cli import main
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.company import (
    apply_company_realm,
    broker_receipts,
    plan_company_realm,
    plan_company_removal,
    remove_company_realm,
)
from ai_grid_e2e.keycloak.realm import RealmOptions, apply_realm
from ai_grid_e2e.keycloak.transport import Keycloak
from tests.support.fakes import BASE, COMPANY, SHARED, Server

SECRET = "private-broker-credential-123"
OPTIONS = RealmOptions("qe-example")
CLIENT = COMPANY + "/clients/broker-id"


class CompanyServer(Server):
    def handle(self, request):
        response = super().handle(request)
        path = request.url.path.removeprefix("/auth")
        if request.method == "GET" and path == COMPANY and response.is_success:
            return httpx.Response(200, json={**response.json(), "id": "realm-id"})
        if request.method == "POST" and path == COMPANY + "/clients" and response.is_success:
            self.data[CLIENT + "/client-secret"] = {"value": SECRET}
        if (
            request.method == "POST"
            and path == CLIENT + "/protocol-mappers/models"
            and response.is_success
        ):
            for mapper in self.data[path]:
                if mapper["config"].get("usermodel.clientRoleMapping.rolePrefix") == "":
                    mapper["config"].pop("usermodel.clientRoleMapping.rolePrefix")
        return response


@pytest.fixture
def company(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    server = CompanyServer()
    with httpx.Client(base_url=BASE + "/", transport=httpx.MockTransport(server.handle)) as http:
        yield server, Keycloak(http, token="secret-admin-token")


def test_preview_has_no_server_or_secret_file_writes(company):
    server, kc = company
    plan = plan_company_realm(kc, OPTIONS)
    assert "Create company saas-broker client" in plan.actions
    assert "Save private broker client secret" in plan.actions
    assert plan.summary()["broker_redirect_uri"] == BASE + "/realms/saas/broker/qe-example/endpoint"
    assert not server.writes
    assert not Path(".secrets").exists() and not Path(".state").exists()


def test_create_exports_exact_private_bytes_and_preserves_shared_realm(company):
    server, kc = company
    shared_before = json.dumps(
        {k: v for k, v in server.data.items() if k.startswith(SHARED)}, sort_keys=True
    )
    result = apply_company_realm(kc, OPTIONS)
    output = Path(result["secret_file"])
    assert output.read_bytes() == SECRET.encode()  # No trailing newline in a client secret.
    assert output.stat().st_mode & 0o777 == 0o600
    assert output.parent.stat().st_mode & 0o777 == 0o700
    for directory in (".secrets", ".secrets/realms", ".state", ".state/realms"):
        assert Path(directory).stat().st_mode & 0o777 == 0o700
    receipts = broker_receipts(kc, OPTIONS.name)
    assert receipts.path.stat().st_mode & 0o777 == 0o600
    assert SECRET not in receipts.path.read_text() + json.dumps(result) + repr(
        plan_company_realm(kc, OPTIONS)
    )
    assert {r["name"] for r in server.data[CLIENT + "/roles"]} == {"users", "admins"}
    mappers = server.data[CLIENT + "/protocol-mappers/models"]
    assert {m["protocolMapper"] for m in mappers} == {
        "oidc-group-membership-mapper",
        "oidc-usermodel-client-role-mapper",
    }
    assert all(m["config"]["access.token.claim"] == "false" for m in mappers)
    assert (
        json.dumps({k: v for k, v in server.data.items() if k.startswith(SHARED)}, sort_keys=True)
        == shared_before
    )
    assert all(
        path == "/admin/realms" or path.startswith(COMPANY + "/") for _, path, _ in server.writes
    )
    writes, inode = list(server.writes), output.stat().st_ino
    assert apply_company_realm(kc, OPTIONS)["actions"] == []
    assert server.writes == writes and output.stat().st_ino == inode


def test_existing_directory_can_be_prepared_without_adopting_realm(company):
    server, kc = company
    server.data[COMPANY] = {"realm": "qe-example", "enabled": True}
    server.data[COMPANY + "/clients"] = []
    result = apply_company_realm(kc, OPTIONS)
    assert "attributes" not in server.data[COMPANY]
    with pytest.raises(AgError, match="ownership"):
        remove_company_realm(kc, OPTIONS.name)
    assert Path(result["secret_file"]).exists()
    remove_company_realm(kc, OPTIONS.name, allow_unmanaged=True)
    assert not Path(result["secret_file"]).exists()


@pytest.mark.parametrize("prefix", [None, "", "unexpected-prefix"])
def test_roles_mapper_empty_prefix_roundtrip_preserves_real_conflict_checks(company, prefix):
    server, kc = company
    result = apply_company_realm(kc, OPTIONS)
    mapper = next(
        m
        for m in server.data[CLIENT + "/protocol-mappers/models"]
        if m["config"]["claim.name"] == "roles"
    )
    assert "usermodel.clientRoleMapping.rolePrefix" not in mapper["config"]
    mapper["config"]["usermodel.clientRoleMapping.rolePrefix"] = prefix
    server.writes.clear()
    if prefix == "unexpected-prefix":
        with pytest.raises(AgError, match="Conflicting mapper"):
            apply_company_realm(kc, OPTIONS)
    else:
        assert apply_company_realm(kc, OPTIONS)["secret_file"] == result["secret_file"]
    assert not server.writes


@pytest.mark.parametrize("conflict", ["callback", "grant", "mapper", "scopes"])
def test_incompatible_existing_broker_is_never_overwritten(company, conflict):
    server, kc = company
    apply_company_realm(kc, OPTIONS)
    if conflict == "callback":
        server.data[CLIENT]["redirectUris"] = ["https://wrong.test"]
    elif conflict == "grant":
        server.data[CLIENT]["directAccessGrantsEnabled"] = True
    elif conflict == "mapper":
        server.data[CLIENT + "/protocol-mappers/models"][0]["config"]["full.path"] = "true"
    else:
        server.data[CLIENT + "/default-client-scopes"] = []
    server.writes.clear()
    with pytest.raises(AgError):
        apply_company_realm(kc, OPTIONS)
    assert not server.writes


def test_unowned_file_and_public_directory_fail_before_remote_creation(company, tmp_path):
    server, kc = company
    output = tmp_path / "existing.secret"
    output.write_text("unrelated")
    with pytest.raises(AgError, match="already exists"):
        apply_company_realm(kc, OPTIONS, secret_file=output)
    directory = tmp_path / "public"
    directory.mkdir(mode=0o755)
    with pytest.raises(AgError, match="0700"):
        apply_company_realm(kc, OPTIONS, secret_file=directory / "broker.secret")
    assert not server.writes and output.read_text() == "unrelated"


def test_remove_deletes_only_owned_file_after_remote_absence_and_is_repeatable(company):
    server, kc = company
    result = apply_company_realm(kc, OPTIONS)
    output = Path(result["secret_file"])
    unrelated = output.parent / "unrelated"
    unrelated.write_text("keep")
    server.fail_path = COMPANY
    with pytest.raises(AgError):
        remove_company_realm(kc, OPTIONS.name)
    assert output.exists() and broker_receipts(kc, OPTIONS.name).records
    server.fail_path = None
    plan = plan_company_removal(kc, OPTIONS.name)
    assert "Remove owned local broker-secret export and receipt" in plan.actions
    remove_company_realm(kc, OPTIONS.name)
    assert COMPANY not in server.data and not output.exists()
    assert not broker_receipts(kc, OPTIONS.name).records
    assert unrelated.read_text() == "keep"
    assert remove_company_realm(kc, OPTIONS.name)["completed_actions"] == []


@pytest.mark.parametrize("change", ["contents", "symlink", "replacement", "permissions"])
def test_changed_exports_refuse_cleanup_before_realm_deletion(company, change):
    server, kc = company
    output = Path(apply_company_realm(kc, OPTIONS)["secret_file"])
    if change == "contents":
        output.write_bytes(b"different")
    elif change == "permissions":
        output.chmod(0o644)
    else:
        replacement = output.with_name("replacement")
        replacement.write_bytes(output.read_bytes())
        replacement.chmod(0o600)
        if change == "symlink":
            output.unlink()
            output.symlink_to(replacement)
        else:
            replacement.replace(output)
    server.writes.clear()
    with pytest.raises(AgError):
        remove_company_realm(kc, OPTIONS.name, allow_unmanaged=True)
    assert not server.writes and output.exists()


def test_dependencies_and_protections_preserve_export(company):
    server, kc = company
    output = Path(apply_company_realm(kc, OPTIONS)["secret_file"])
    server.data[SHARED + "/identity-provider/instances"].append(
        {"alias": "company", "config": {"issuer": BASE + "/realms/qe-example"}}
    )
    server.writes.clear()
    with pytest.raises(AgError, match="IdP still uses"):
        remove_company_realm(kc, OPTIONS.name, allow_unmanaged=True)
    with pytest.raises(AgError, match="protected"):
        remove_company_realm(kc, "saas", allow_unmanaged=True)
    assert not server.writes and output.exists()


@pytest.mark.parametrize("missing", ["realm", "file"])
def test_cleanup_recovers_when_realm_or_export_was_already_removed(company, missing):
    server, kc = company
    output = Path(apply_company_realm(kc, OPTIONS)["secret_file"])
    if missing == "realm":
        kc.api(COMPANY, "DELETE")
    else:
        output.unlink()
    remove_company_realm(kc, OPTIONS.name)
    assert not output.exists() and not broker_receipts(kc, OPTIONS.name).records


def test_empty_reservation_and_fsync_failure_can_recover_without_rotating_secret(
    company, monkeypatch
):
    server, kc = company
    output = Path(apply_company_realm(kc, OPTIONS)["secret_file"])
    output.write_bytes(b"")
    server.writes.clear()
    original = os.fsync

    def fail_secret_sync(fd):
        if Path(f"/proc/self/fd/{fd}").resolve() == output:
            raise OSError("disk error")
        original(fd)

    with monkeypatch.context() as patch:
        patch.setattr("os.fsync", fail_secret_sync)
        with pytest.raises(AgError, match="Cannot save broker secret"):
            apply_company_realm(kc, OPTIONS)
    assert output.read_bytes() == SECRET.encode()
    assert apply_company_realm(kc, OPTIONS)["status"] == "configured"
    assert not server.writes


def test_receipt_failure_does_not_write_secret_or_strand_unowned_output(company, monkeypatch):
    server, kc = company
    plan = plan_company_realm(kc, OPTIONS)
    with monkeypatch.context() as patch:
        patch.setattr(
            "ai_grid_e2e.ownership.write_private", Mock(side_effect=AgError("save failed"))
        )
        with pytest.raises(AgError, match="save failed"):
            apply_company_realm(kc, OPTIONS)
    assert not plan.secret_file.exists()
    writes = list(server.writes)
    apply_company_realm(kc, OPTIONS)
    assert server.writes == writes


def test_rotated_remote_secret_does_not_overwrite_export(company):
    server, kc = company
    output = Path(apply_company_realm(kc, OPTIONS)["secret_file"])
    server.data[CLIENT + "/client-secret"]["value"] = "rotated-value"
    server.writes.clear()
    with pytest.raises(AgError, match="differs from Keycloak"):
        apply_company_realm(kc, OPTIONS)
    assert output.read_bytes() == SECRET.encode() and not server.writes


def test_cli_uses_same_library_and_requires_confirmation_for_file_cleanup(
    company, monkeypatch, capsys
):
    server, kc = company

    @contextmanager
    def connection(args):
        yield kc, []

    monkeypatch.setattr("ai_grid_e2e.realm_cli.keycloak_connection", connection)
    common = ["--url", BASE, "-o", "json"]
    assert (
        main(
            [
                "create",
                "realm",
                OPTIONS.name,
                *common,
                "--secret-file",
                ".secrets/company.secret",
                "--apply",
            ]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    output = Path(result["secret_file"])
    assert output.read_bytes() == SECRET.encode()
    server.writes.clear()
    assert main(["remove", "realm", OPTIONS.name, *common, "--apply"]) == 1
    assert "confirmation" in capsys.readouterr().err
    assert output.exists() and not server.writes
    assert (
        main(["remove", "realm", OPTIONS.name, *common, "--apply", "--confirm-realm", OPTIONS.name])
        == 0
    )
    captured = capsys.readouterr()
    assert not output.exists()
    audit = "".join(p.read_text() for p in Path(".logs").glob("*.log"))
    assert SECRET not in audit + captured.out + captured.err


def test_bare_directory_helper_remains_available_for_external_idp_setups(company):
    server, kc = company
    apply_realm(kc, OPTIONS)
    assert not server.data[COMPANY + "/clients"]
    assert not Path(".secrets").exists()
