"""CPA-GIT-13/RHAI-19925 (P0/Partial): reference-IdP setup safety, not live acceptance."""

import base64
import json
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e.broker_secrets import SecretOwner, secret_name
from ai_grid_e2e.cli import main
from ai_grid_e2e.cluster_discovery import ClusterAccess
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.company import (
    apply_company_realm,
    plan_company_realm,
    plan_company_removal,
    remove_company_realm,
)
from ai_grid_e2e.keycloak.realm import RealmOptions, apply_realm
from ai_grid_e2e.keycloak.transport import Keycloak
from tests.support.fakes import (
    BASE,
    CLIENT,
    COMPANY,
    SHARED,
    CompanyServer,
    FakeBrokerSecret,
)
from tests.support.fakes import (
    BROKER_SECRET as SECRET,
)

OPTIONS = RealmOptions("qe-example")
ISSUER = BASE + "/realms/qe-example"
OIDC = ISSUER + "/protocol/openid-connect"
IDP = {
    "title": "qe-example",
    "config": {
        "clientId": "saas-broker",
        "clientSecretSecretName": "qe-example-broker",
        "issuer": ISSUER,
        "authorizationUrl": OIDC + "/auth",
        "tokenUrl": OIDC + "/token",
        "userInfoUrl": OIDC + "/userinfo",
        "jwksUrl": OIDC + "/certs",
        "logoutUrl": OIDC + "/logout",
    },
}
SECRET_KEY = ("ai-grid-idp-secrets", "qe-example-broker")


@pytest.fixture
def company(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    server = CompanyServer()
    with httpx.Client(base_url=BASE + "/", transport=httpx.MockTransport(server.handle)) as http:
        yield server, Keycloak(http, token="secret-admin-token")


def hub(store, name="qe-example-broker"):
    return FakeBrokerSecret(name, store, access=ClusterAccess("hub", "hub"))


def targets(store):
    return {"broker_secret": hub(store), "idp_file": Path("idp/qe-example.json")}


def stored_secret(store) -> bytes:
    return base64.b64decode(store[SECRET_KEY]["data"]["client-secret"])


def test_preview_has_no_server_secret_or_file_writes(company):
    server, kc = company
    store: dict = {}
    plan = plan_company_realm(kc, OPTIONS, **targets(store))
    assert "Create company saas-broker client" in plan.actions
    assert (
        "Create CPA broker Secret ai-grid-idp-secrets/qe-example-broker (key client-secret)"
        in plan.actions
    )
    assert f"Write organization IdP config {Path('idp/qe-example.json').absolute()}" in plan.actions
    assert plan.summary()["broker_redirect_uri"] == BASE + "/realms/saas/broker/qe-example/endpoint"
    assert not server.writes and not store
    assert not Path("idp").exists() and not Path(".secrets").exists()


def test_create_writes_secret_and_idp_config_and_preserves_shared_realm(company):
    server, kc = company
    store: dict = {}
    shared_before = json.dumps(
        {k: v for k, v in server.data.items() if k.startswith(SHARED)}, sort_keys=True
    )
    result = apply_company_realm(kc, OPTIONS, **targets(store))
    assert result["broker_secret"] == {
        "name": "qe-example-broker",
        "namespace": "ai-grid-idp-secrets",
        "context": "hub",
        "key": "client-secret",
    }
    assert stored_secret(store) == SECRET.encode()
    assert store[SECRET_KEY]["metadata"]["annotations"] == {
        "ai-grid-e2e/keycloak-url": BASE,
        "ai-grid-e2e/realm": "qe-example",
        "ai-grid-e2e/realm-id": "realm-id",
    }
    idp_file = Path(result["idp_config_file"])
    assert json.loads(idp_file.read_text()) == IDP
    assert idp_file.stat().st_mode & 0o777 == 0o600
    assert SECRET not in idp_file.read_text() + json.dumps(result)
    assert not Path(".secrets").exists()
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
    writes, inode = list(server.writes), idp_file.stat().st_ino
    assert plan_company_realm(kc, OPTIONS, **targets(store)).actions == []
    assert apply_company_realm(kc, OPTIONS, **targets(store))["completed_actions"] == []
    assert server.writes == writes and idp_file.stat().st_ino == inode and len(store) == 1


def test_idp_config_file_is_what_organization_creation_accepts(company):
    from ai_grid_e2e.identity_providers import identity_provider

    _, kc = company
    result = apply_company_realm(kc, OPTIONS, **targets({}))
    document = json.loads(Path(result["idp_config_file"]).read_text())
    assert identity_provider(document, "qe-example")["config"]["clientSecretSecretName"] == (
        "qe-example-broker"
    )


def test_existing_directory_can_be_prepared_without_adopting_realm(company):
    server, kc = company
    store: dict = {}
    server.data[COMPANY] = {"realm": "qe-example", "enabled": True}
    server.data[COMPANY + "/clients"] = []
    apply_company_realm(kc, OPTIONS, **targets(store))
    assert "attributes" not in server.data[COMPANY]
    with pytest.raises(AgError, match="ownership"):
        remove_company_realm(kc, OPTIONS.name, **targets(store))
    assert store and Path("idp/qe-example.json").exists()
    remove_company_realm(kc, OPTIONS.name, allow_unmanaged=True, **targets(store))
    assert not store and not Path("idp/qe-example.json").exists()


@pytest.mark.parametrize("prefix", [None, "", "unexpected-prefix"])
def test_roles_mapper_empty_prefix_roundtrip_preserves_real_conflict_checks(company, prefix):
    server, kc = company
    apply_company_realm(kc, OPTIONS)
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
        assert apply_company_realm(kc, OPTIONS)["status"] == "configured"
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


def test_other_idp_config_file_is_overwritten(company):
    server, kc = company
    output = Path("idp/qe-example.json")
    output.parent.mkdir(mode=0o700)
    output.write_text(json.dumps({"config": {"issuer": "https://elsewhere.test"}}))
    output.chmod(0o600)
    plan = plan_company_realm(kc, OPTIONS, **targets({}))
    assert f"Overwrite organization IdP config {output.absolute()}" in plan.actions
    apply_company_realm(kc, OPTIONS, **targets({}))
    assert json.loads(output.read_text()) == IDP
    assert output.stat().st_mode & 0o777 == 0o600


def test_non_private_idp_config_file_is_refused_before_remote_creation(company):
    server, kc = company
    output = Path("idp/qe-example.json")
    output.parent.mkdir(mode=0o700)
    output.write_text(json.dumps({"config": {"issuer": "https://elsewhere.test"}}))
    output.chmod(0o644)
    with pytest.raises(AgError, match="not a private JSON file"):
        apply_company_realm(kc, OPTIONS, **targets({}))
    assert not server.writes
    assert json.loads(output.read_text()) == {"config": {"issuer": "https://elsewhere.test"}}


def test_unowned_or_changed_broker_secret_is_never_overwritten(company):
    server, kc = company
    store: dict = {}
    hub(store).create(b"other", SecretOwner(BASE, "other-realm", "other-id"))
    with pytest.raises(AgError, match="not created for this realm"):
        plan_company_realm(kc, OPTIONS, broker_secret=hub(store))
    assert not server.writes
    store.clear()
    hub(store).create(b"stale-value", SecretOwner(BASE, "qe-example", "realm-id"))
    with pytest.raises(AgError, match="differs from the realm's broker client secret"):
        apply_company_realm(kc, OPTIONS, broker_secret=hub(store))
    assert stored_secret(store) == b"stale-value"


def test_rotated_keycloak_secret_does_not_overwrite_the_hub_secret(company):
    server, kc = company
    store: dict = {}
    apply_company_realm(kc, OPTIONS, broker_secret=hub(store))
    server.data[CLIENT + "/client-secret"]["value"] = "rotated-value"
    server.writes.clear()
    with pytest.raises(AgError, match="differs"):
        apply_company_realm(kc, OPTIONS, broker_secret=hub(store))
    assert stored_secret(store) == SECRET.encode() and not server.writes


def test_remove_deletes_owned_secret_and_idp_file_only_after_realm_deletion(company):
    server, kc = company
    store: dict = {}
    apply_company_realm(kc, OPTIONS, **targets(store))
    server.fail_path = COMPANY
    with pytest.raises(AgError):
        remove_company_realm(kc, OPTIONS.name, **targets(store))
    assert store and Path("idp/qe-example.json").exists()
    server.fail_path = None
    plan = plan_company_removal(kc, OPTIONS.name, **targets(store))
    assert "Remove owned CPA broker Secret ai-grid-idp-secrets/qe-example-broker" in plan.actions
    assert f"Remove organization IdP config {Path('idp/qe-example.json').absolute()}" in (
        plan.actions
    )
    remove_company_realm(kc, OPTIONS.name, **targets(store))
    assert COMPANY not in server.data and not store
    assert not Path("idp/qe-example.json").exists()
    assert remove_company_realm(kc, OPTIONS.name, **targets(store))["completed_actions"] == []


def test_remove_retains_foreign_secret_and_changed_idp_file(company):
    server, kc = company
    store: dict = {}
    apply_company_realm(kc, OPTIONS, idp_file=Path("idp/qe-example.json"))
    hub(store).create(b"x", SecretOwner(BASE, "other-realm", "other-id"))
    output = Path("idp/qe-example.json")
    output.write_text(json.dumps({**IDP, "title": "edited"}))
    plan = plan_company_removal(kc, OPTIONS.name, **targets(store))
    assert not any("Secret" in a or "IdP config" in a for a in plan.actions)
    retained = plan.summary()["retained"]
    assert "Secret ai-grid-idp-secrets/qe-example-broker: not created for this realm" in retained
    assert f"{output.absolute()}: changed since creation" in retained
    remove_company_realm(kc, OPTIONS.name, **targets(store))
    assert len(store) == 1 and output.exists()


def test_dependencies_and_protections_preserve_secret_and_idp_file(company):
    server, kc = company
    store: dict = {}
    apply_company_realm(kc, OPTIONS, **targets(store))
    server.data[SHARED + "/identity-provider/instances"].append(
        {"alias": "company", "config": {"issuer": BASE + "/realms/qe-example"}}
    )
    server.writes.clear()
    with pytest.raises(AgError, match="IdP still uses"):
        remove_company_realm(kc, OPTIONS.name, allow_unmanaged=True, **targets(store))
    with pytest.raises(AgError, match="protected"):
        remove_company_realm(kc, "saas", allow_unmanaged=True)
    assert not server.writes and store and Path("idp/qe-example.json").exists()


def test_default_secret_name_follows_realm_and_cpa_name_rule():
    assert secret_name("acme-corp") == "acme-corp-broker"
    assert secret_name("acme-corp", "custom.broker") == "custom.broker"
    with pytest.raises(AgError, match="--secret-name"):
        secret_name("Acme_Corp")


def test_cli_reports_secret_and_idp_file_and_requires_confirmation_for_removal(
    company, monkeypatch, capsys, hub_secrets
):
    server, kc = company

    @contextmanager
    def connection(args):
        yield kc, []

    monkeypatch.setattr("ai_grid_e2e.realm_cli.keycloak_connection", connection)
    assert main(["create", "realm", OPTIONS.name, "--url", BASE, "--apply"]) == 0
    output = capsys.readouterr().out
    assert (
        "CPA broker Secret: qe-example-broker (namespace ai-grid-idp-secrets, "
        "key client-secret, context hub)" in output
    )
    idp_file = Path(".config/idp/qe-example.json").absolute()
    assert (
        f"Organization IdP config (ag create organization --idp-config-file): {idp_file}" in output
    )
    assert json.loads(idp_file.read_text()) == IDP
    assert SECRET_KEY in hub_secrets
    common = ["--url", BASE, "-o", "json"]
    server.writes.clear()
    assert main(["remove", "realm", OPTIONS.name, *common, "--apply"]) == 1
    assert "confirmation" in capsys.readouterr().err
    assert idp_file.exists() and SECRET_KEY in hub_secrets and not server.writes
    assert (
        main(["remove", "realm", OPTIONS.name, *common, "--apply", "--confirm-realm", OPTIONS.name])
        == 0
    )
    captured = capsys.readouterr()
    assert not idp_file.exists() and SECRET_KEY not in hub_secrets
    audit = "".join(p.read_text() for p in Path(".logs").glob("*.log"))
    assert SECRET not in audit + captured.out + captured.err


def test_bare_directory_helper_remains_available_for_external_idp_setups(company):
    server, kc = company
    apply_realm(kc, OPTIONS)
    assert not server.data[COMPANY + "/clients"]
    assert not Path(".secrets").exists()


def realm_groups(server) -> dict[str, dict]:
    return {g["name"]: g for g in server.data.get(COMPANY + "/groups", [])}


def test_realm_creation_adds_owned_default_groups_for_the_pickers(company):
    from ai_grid_e2e.keycloak.groups import GROUP_MARKER
    from ai_grid_e2e.keycloak.users import company_directory_groups

    server, kc = company
    plan = plan_company_realm(kc, OPTIONS)
    assert {"Create group qe-example/admins", "Create group qe-example/users"} <= set(plan.actions)
    result = apply_company_realm(kc, OPTIONS)
    assert result["groups"] == ["admins", "users"]
    groups = realm_groups(server)
    assert set(groups) == {"admins", "users"}
    assert all(GROUP_MARKER.owns(group) for group in groups.values())
    # The user and subscription pickers both list the realm's groups from this source.
    assert set(company_directory_groups(kc, "qe-example")) == {"admins", "users"}
    assert plan_company_realm(kc, OPTIONS).actions == []


@pytest.mark.parametrize(
    ("groups", "expected"), [(("research", "ops"), {"research", "ops"}), ((), set())]
)
def test_supplied_groups_replace_the_defaults(company, groups, expected):
    server, kc = company
    apply_company_realm(kc, OPTIONS, groups=groups)
    assert set(realm_groups(server)) == expected


def test_existing_groups_are_reused_without_changes(company):
    server, kc = company
    apply_company_realm(kc, OPTIONS, groups=("users",))
    server.writes.clear()
    result = apply_company_realm(kc, OPTIONS)
    assert set(realm_groups(server)) == {"admins", "users"}
    assert [path for _, path, _ in server.writes] == [
        COMPANY + "/groups",
        COMPANY + "/groups/group-2/role-mappings/clients/broker-id",
    ]
    assert result["completed_actions"] == [
        "Create group qe-example/admins",
        "Grant saas-broker role admins to group qe-example/admins",
    ]


def test_role_groups_grant_their_broker_roles_and_rerun_repairs_missing_mappings(company):
    """Groups admins/users carry the saas-broker role of the same name; other groups none."""
    server, kc = company
    apply_company_realm(kc, OPTIONS, groups=("admins", "users", "research"))
    groups = {g["name"]: g["id"] for g in server.data[COMPANY + "/groups"]}

    def granted(name):
        path = COMPANY + "/groups/" + groups[name] + "/role-mappings/clients/broker-id"
        return [role["name"] for role in server.data.get(path, [])]

    assert (granted("admins"), granted("users"), granted("research")) == (["admins"], ["users"], [])
    # A realm made before groups granted roles: re-running adds only the missing mapping.
    server.data[COMPANY + "/groups/" + groups["admins"] + "/role-mappings/clients/broker-id"] = []
    server.writes.clear()
    result = apply_company_realm(kc, OPTIONS, groups=("admins", "users", "research"))
    assert result["completed_actions"] == [
        "Grant saas-broker role admins to group qe-example/admins"
    ]
    assert granted("admins") == ["admins"]
    assert len(server.writes) == 1


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ([], {"admins", "users"}),
        (["--group", "a", "--group", "b"], {"a", "b"}),
        (["--no-groups"], set()),
    ],
)
def test_cli_group_options(company, monkeypatch, capsys, flags, expected):
    server, kc = company

    @contextmanager
    def connection(args):
        yield kc, []

    monkeypatch.setattr("ai_grid_e2e.realm_cli.keycloak_connection", connection)
    args = ["create", "realm", OPTIONS.name, "--url", BASE, *flags, "--apply", "-o", "json"]
    assert main(args) == 0
    assert set(realm_groups(server)) == expected
    assert set(json.loads(capsys.readouterr().out)["groups"]) == expected


def test_cli_refuses_group_and_no_groups_together(company, monkeypatch, capsys):
    server, kc = company

    @contextmanager
    def connection(args):
        yield kc, []

    monkeypatch.setattr("ai_grid_e2e.realm_cli.keycloak_connection", connection)
    args = ["create", "realm", OPTIONS.name, "--url", BASE, "--group", "a", "--no-groups"]
    assert main(args) == 1
    assert "--group or --no-groups" in capsys.readouterr().err
    assert not server.writes


LOGOUT = BASE + "/realms/saas/broker/qe-example/endpoint/logout_response"


def test_broker_allows_post_logout_return_to_shared_broker(company):
    server, kc = company
    plan = plan_company_realm(kc, OPTIONS)
    assert plan.summary()["broker_post_logout_redirect_uri"] == LOGOUT
    assert "Allow saas-broker post-logout redirect " + LOGOUT in plan.actions
    apply_company_realm(kc, OPTIONS)
    attributes = server.data[CLIENT]["attributes"]
    assert attributes["post.logout.redirect.uris"] == LOGOUT


def test_existing_broker_without_post_logout_uri_is_repaired(company):
    server, kc = company
    apply_company_realm(kc, OPTIONS)
    server.data[CLIENT]["attributes"] = {
        "post.logout.redirect.uris": "https://other.test/done",
        "unrelated": "kept",
    }
    plan = plan_company_realm(kc, OPTIONS)
    assert plan.actions == ["Allow saas-broker post-logout redirect " + LOGOUT]
    server.writes.clear()
    apply_company_realm(kc, OPTIONS)
    assert [(method, path) for method, path, _ in server.writes] == [("PUT", CLIENT)]
    assert server.data[CLIENT]["attributes"] == {
        "post.logout.redirect.uris": "https://other.test/done##" + LOGOUT,
        "unrelated": "kept",
    }
    assert plan_company_realm(kc, OPTIONS).actions == []
