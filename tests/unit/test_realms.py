"""Offline contract checks for create/preview/retry without a live Keycloak."""

import copy
import json
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e.cli import main
from ai_grid_e2e.keycloak.realm import (
    RealmOptions,
    profile_update,
)
from ai_grid_e2e.keycloak.transport import Keycloak, KeycloakError
from tests.support.fakes import Server
from tests.support.legacy_realm import apply_legacy_realm as apply_realm
from tests.support.legacy_realm import plan_connection as plan_realm
from tests.support.legacy_removal import plan_removal, remove_realm

BASE = "https://keycloak.test/auth"
COMPANY = "/admin/realms/qe-example"
SHARED = "/admin/realms/saas"


def test_plain_realm_create_and_retry(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    options = RealmOptions("qe-example")
    assert plan_realm(kc, options).actions == ["Create company realm qe-example"]
    assert not server.writes
    result = apply_realm(kc, options)
    assert result["status"] == "configured"
    assert len(server.writes) == 1
    assert apply_realm(kc, options)["actions"] == []
    assert len(server.writes) == 1


def test_company_plan_derives_callbacks_and_never_writes(
    environment: tuple[Server, Keycloak],
) -> None:
    server, kc = environment
    plan = plan_realm(kc, RealmOptions("qe-example", connect_to_grid=True, domain="company.test"))
    summary = plan.summary()
    assert summary["broker_redirect_uri"] == BASE + "/realms/saas/broker/qe-example/endpoint"
    assert summary["existing_portal_redirect_uris"] == ["https://portal.test/oauth2/callback"]
    assert summary["discovery_url"] == BASE + "/realms/qe-example/.well-known/openid-configuration"
    assert "secret-admin-token" not in json.dumps(summary)
    assert not server.writes


def test_complete_company_configuration_is_additive_and_repeatable(
    environment: tuple[Server, Keycloak],
) -> None:
    server, kc = environment
    shared_before = copy.deepcopy(server.data[SHARED + "/clients/portal/protocol-mappers/models"])
    result = apply_realm(
        kc, RealmOptions("qe-example", connect_to_grid=True, domain="company.test")
    )
    assert result["organization_id"] == "actual-generated-org-id"
    assert "broker-secret" not in json.dumps(result)
    assert server.data[SHARED + "/clients/portal/protocol-mappers/models"] == shared_before
    provider = server.data[SHARED + "/identity-provider/instances/qe-example"]
    assert provider["config"]["clientSecret"] == "broker-secret"
    assert provider["config"]["validateSignature"] == "true"
    assert provider["trustEmail"] is False
    mappers = server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"]
    assert mappers[1]["config"]["claim.name"] == r"https://redhat\.com/maas/orgs"
    assert all(m["config"]["access.token.claim"] == "false" for m in mappers)
    assert server.data[COMPANY + "/users/profile"]["attributes"][0] == {"name": "email"}
    writes = len(server.writes)
    assert (
        apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True, domain="company.test"))[
            "actions"
        ]
        == []
    )
    assert len(server.writes) == writes
    assert all("/clients/portal" not in path for _, path, _ in server.writes)


def test_missing_shared_contract_fails_before_any_writes(
    environment: tuple[Server, Keycloak],
) -> None:
    server, kc = environment
    server.data[SHARED]["organizationsEnabled"] = False
    with pytest.raises(KeycloakError, match="Organizations enabled"):
        apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    assert not server.writes


def test_conflicting_callback_fails_without_overwrite(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    options = RealmOptions("qe-example", connect_to_grid=True)
    apply_realm(kc, options)
    server.data[COMPANY + "/clients"][0]["redirectUris"] = ["https://wrong.test/*"]
    writes = len(server.writes)
    with pytest.raises(KeycloakError, match="incompatible"):
        apply_realm(kc, options)
    assert len(server.writes) == writes


def test_failure_leaves_explicit_partial_state_and_can_be_retried(
    environment: tuple[Server, Keycloak],
) -> None:
    server, kc = environment
    options = RealmOptions("qe-example", connect_to_grid=True)
    server.fail_path = SHARED + "/identity-provider/instances"
    with pytest.raises(KeycloakError, match="may be partial") as caught:
        apply_realm(kc, options)
    assert "secret-error-body" not in str(caught.value)
    assert COMPANY in server.data
    server.fail_path = None
    assert apply_realm(kc, options)["status"] == "configured"
    assert sum(path == "/admin/realms" for _, path, _ in server.writes) == 1


@pytest.mark.parametrize("name", ["master", "saas", "../other", "", "a/b"])
def test_protected_and_invalid_realms_are_rejected(name: str) -> None:
    with pytest.raises(KeycloakError):
        RealmOptions(name).validate()


def test_profile_rejects_self_editable_grants() -> None:
    with pytest.raises(KeycloakError, match="administrator-only"):
        profile_update(
            {
                "attributes": [
                    {
                        "name": "maas_groups",
                        "multivalued": True,
                        "permissions": {"edit": ["user"], "view": ["user"]},
                    }
                ]
            }
        )


def test_connected_removal_previews_then_cleans_all_owned_resources(
    environment: tuple[Server, Keycloak],
) -> None:
    server, kc = environment
    shared_before = copy.deepcopy(server.data)
    apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    writes = len(server.writes)
    plan = plan_removal(kc, "qe-example", realm_only=False)
    assert len(server.writes) == writes
    assert "later additions" in plan.summary()["warnings"][0]
    assert len(plan.actions) == 4  # unlink, organization, provider, company realm
    result = remove_realm(kc, "qe-example", realm_only=False)
    assert result["status"] == "removed"
    assert result["actions"] == []
    assert COMPANY not in server.data
    assert server.data == shared_before
    writes = len(server.writes)
    assert remove_realm(kc, "qe-example", realm_only=False)["completed_actions"] == []
    assert len(server.writes) == writes


def test_cleanup_after_partial_creation(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    server.fail_path = SHARED + "/identity-provider/instances"
    with pytest.raises(KeycloakError, match="partial"):
        apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    server.fail_path = None
    remove_realm(kc, "qe-example", realm_only=False)
    assert COMPANY not in server.data
    assert server.data[SHARED + "/organizations"] == []


def test_removal_retries_after_delete_failure(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    server.fail_path = SHARED + "/identity-provider/instances/qe-example"
    with pytest.raises(KeycloakError, match="Removal may be partial"):
        remove_realm(kc, "qe-example", realm_only=False)
    assert COMPANY in server.data  # inventory retained until shared cleanup finishes
    assert not server.data[SHARED + "/organizations"]
    server.fail_path = None
    assert remove_realm(kc, "qe-example", realm_only=False)["status"] == "removed"


def test_reused_realm_survives_removal(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    server.data[COMPANY] = {"realm": "qe-example", "attributes": {"existing": "preserve"}}
    server.data[COMPANY + "/clients"] = []
    server.data[COMPANY + "/users/profile"] = {"attributes": [{"name": "email"}]}
    apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    remove_realm(kc, "qe-example", realm_only=False)
    assert server.data[COMPANY]["attributes"]["existing"] == "preserve"
    assert server.data[COMPANY + "/clients"] == []
    assert server.data[COMPANY + "/users/profile"] == {"attributes": [{"name": "email"}]}
    assert plan_removal(kc, "qe-example", realm_only=False).actions == []
    # A second create/cleanup cycle is also supported on the reused realm.
    apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    assert remove_realm(kc, "qe-example", realm_only=False)["status"] == "removed"


def test_reused_containers_preserved_but_added_children_and_link_removed(
    environment: tuple[Server, Keycloak],
) -> None:
    from ai_grid_e2e.keycloak.ownership import INVENTORY, OWNER

    server, kc = environment
    options = RealmOptions("qe-example", connect_to_grid=True)
    apply_realm(kc, options)
    # Model a compatible pre-existing company setup with no utility ownership.
    del server.data[COMPANY]["attributes"][INVENTORY]
    broker = server.data[COMPANY + "/clients"][0]
    del broker["attributes"][OWNER]
    org = server.data[SHARED + "/organizations"][0]
    del org["attributes"][OWNER]
    provider = server.data[SHARED + "/identity-provider/instances/qe-example"]
    del provider["config"][OWNER]
    server.data[SHARED + "/organizations/actual-generated-org-id/identity-providers"] = []
    server.data[COMPANY + "/users/profile"] = {"attributes": [{"name": "email"}]}
    upstream = COMPANY + "/clients/broker-id/protocol-mappers/models"
    importers = SHARED + "/identity-provider/instances/qe-example/mappers"
    server.data[upstream] = []
    server.data[importers] = []
    apply_realm(kc, options)
    remove_realm(kc, "qe-example", realm_only=False)
    assert server.data[COMPANY + "/clients"] == [broker]
    assert server.data[SHARED + "/organizations"] == [org]
    assert provider in server.data[SHARED + "/identity-provider/instances"]
    assert server.data[upstream] == []
    assert server.data[importers] == []
    assert server.data[SHARED + "/organizations/actual-generated-org-id/identity-providers"] == []


def test_removal_refuses_untracked_realm(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    server.data[COMPANY] = {"realm": "qe-example"}
    with pytest.raises(KeycloakError, match="no utility ownership"):
        remove_realm(kc, "qe-example", realm_only=False)
    assert server.writes == []


def test_explicit_unmanaged_removal_of_older_realm(environment: tuple[Server, Keycloak]) -> None:
    from ai_grid_e2e.keycloak.ownership import INVENTORY, OWNER

    server, kc = environment
    shared_before = copy.deepcopy(server.data)
    apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    del server.data[COMPANY]["attributes"][INVENTORY]
    del server.data[SHARED + "/organizations"][0]["attributes"][OWNER]
    del server.data[SHARED + "/identity-provider/instances/qe-example"]["config"][OWNER]
    writes = len(server.writes)
    plan = plan_removal(kc, "qe-example", allow_unmanaged=True, realm_only=False)
    assert plan.actions
    assert len(server.writes) == writes
    assert "unmanaged" in " ".join(plan.warnings).lower()
    remove_realm(kc, "qe-example", allow_unmanaged=True, realm_only=False)
    assert server.data == shared_before


def test_unmanaged_cleanup_retry_retains_scope_after_unlink(
    environment: tuple[Server, Keycloak],
) -> None:
    server, kc = environment
    server.data[COMPANY] = {"realm": "qe-example"}
    org_path = SHARED + "/organizations/legacy-org-id"
    org = {"id": "legacy-org-id", "alias": "legacy-org"}
    server.data[SHARED + "/organizations"] = [org]
    server.data[org_path] = org
    server.data[org_path + "/members"] = []
    provider = {
        "alias": "legacy-idp",
        "providerId": "oidc",
        "config": {"issuer": BASE + "/realms/qe-example"},
    }
    provider_path = SHARED + "/identity-provider/instances/legacy-idp"
    server.data[SHARED + "/identity-provider/instances"].append(provider)
    server.data[provider_path] = provider
    server.data[org_path + "/identity-providers"] = [{"alias": "legacy-idp"}]
    server.fail_path = org_path
    with pytest.raises(KeycloakError, match="Removal may be partial"):
        remove_realm(kc, "qe-example", allow_unmanaged=True, realm_only=False)
    assert server.data[org_path + "/identity-providers"] == []
    server.fail_path = None
    assert remove_realm(kc, "qe-example", realm_only=False)["status"] == "removed"
    assert org_path not in server.data
    assert provider_path not in server.data


def test_unmanaged_org_needs_explicit_selection_without_provider_link(
    environment: tuple[Server, Keycloak],
) -> None:
    server, kc = environment
    server.data[COMPANY] = {"realm": "qe-example"}
    org_path = SHARED + "/organizations/legacy-org-id"
    org = {"id": "legacy-org-id", "alias": "qe-example"}
    server.data[SHARED + "/organizations"] = [org]
    server.data[org_path] = org
    server.data[org_path + "/members"] = []
    server.data[org_path + "/identity-providers"] = []
    preview = plan_removal(kc, "qe-example", allow_unmanaged=True, realm_only=False)
    assert any("Unlinked organization" in item for item in preview.retained)
    assert not any("Delete organization" in item for item in preview.actions)
    remove_realm(
        kc, "qe-example", allow_unmanaged=True, organization_alias="qe-example", realm_only=False
    )
    assert org_path not in server.data


def test_unmanaged_cleanup_cannot_bypass_organization_members(
    environment: tuple[Server, Keycloak],
) -> None:
    server, kc = environment
    server.data[COMPANY] = {"realm": "qe-example"}
    org_path = SHARED + "/organizations/legacy-org-id"
    server.data[SHARED + "/organizations"] = [{"id": "legacy-org-id", "alias": "qe-example"}]
    server.data[org_path + "/members"] = [{"id": "existing-user"}]
    server.data[org_path + "/identity-providers"] = []
    with pytest.raises(KeycloakError, match="has members"):
        remove_realm(
            kc,
            "qe-example",
            allow_unmanaged=True,
            organization_alias="qe-example",
            realm_only=False,
        )
    assert not server.writes


@pytest.mark.parametrize(
    "name", ["main", "master", "saas", "grid-tenant-1-idp", "grid-tenant-2-idp"]
)
@pytest.mark.parametrize("allow_unmanaged", [False, True])
def test_remove_protects_grid_realms(
    environment: tuple[Server, Keycloak],
    name: str,
    allow_unmanaged: bool,
) -> None:
    server, kc = environment
    with pytest.raises(KeycloakError):
        remove_realm(kc, name, allow_unmanaged=allow_unmanaged, realm_only=False)
    assert server.writes == []


@pytest.mark.parametrize(
    ("terminal", "answer", "flags", "expected"),
    [
        (False, None, [], 1),
        (False, None, ["--confirm-realm", "wrong-realm"], 1),
        (False, None, ["--confirm-realm", "qe-example"], 0),
        (True, "wrong-realm", [], 1),
        (True, "qe-example", [], 0),
        (True, "qe-example", ["--interactive"], 0),
    ],
)
def test_cli_deletion_requires_exact_realm_confirmation(
    environment: tuple[Server, Keycloak],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    terminal: bool,
    answer: str | None,
    flags: list[str],
    expected: int,
) -> None:
    server, kc = environment
    apply_realm(kc, RealmOptions("qe-example"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "secret-admin-token")
    monkeypatch.setattr("sys.stdin.isatty", lambda: terminal)
    monkeypatch.setattr("builtins.input", lambda: answer)
    client_class = httpx.Client

    def client(**kwargs):
        return client_class(**kwargs, transport=httpx.MockTransport(server.handle))

    monkeypatch.setattr("ai_grid_e2e.connections.httpx.Client", client)
    args = ["remove", "realm", "qe-example", "--url", BASE, "-o", "json", *flags]
    if "--interactive" not in flags:
        args.append("--apply")
    assert main(args) == expected
    captured = capsys.readouterr()
    if expected == 0:
        assert COMPANY not in server.data
        assert json.loads(captured.out)["status"] == "removed"
        records = [
            json.loads(line)
            for path in Path(".logs").glob("*.log")
            for line in path.read_text().splitlines()
        ]
        confirmation = next(r for r in records if r["event"] == "deletion_confirmation")
        assert confirmation["accepted"] is True
        execution = next(r for r in records if r["event"] == "execution")
        assert "--confirm-realm" not in execution["replay_argv"]
    else:
        assert COMPANY in server.data
        assert not any(method == "DELETE" for method, _, _ in server.writes)


def test_organization_members_block_cleanup_before_any_deletion(
    environment: tuple[Server, Keycloak],
) -> None:
    server, kc = environment
    apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    server.data[SHARED + "/organizations/actual-generated-org-id/members"] = [{"id": "user"}]
    writes = len(server.writes)
    with pytest.raises(KeycloakError, match="has members"):
        remove_realm(kc, "qe-example", realm_only=False)
    assert len(server.writes) == writes


def test_absent_realm_with_orphaned_owned_resources_is_not_success(
    environment: tuple[Server, Keycloak],
) -> None:
    server, kc = environment
    apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    del server.data[COMPANY]
    with pytest.raises(KeycloakError, match="owned shared resources remain"):
        remove_realm(kc, "qe-example", realm_only=False)


def test_plain_realm_cleanup(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    shared_before = copy.deepcopy(server.data)
    apply_realm(kc, RealmOptions("qe-example"))
    assert len(plan_removal(kc, "qe-example", realm_only=False).actions) == 1
    remove_realm(kc, "qe-example", realm_only=False)
    assert server.data == shared_before


def test_remove_discovers_custom_aliases(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    shared_before = copy.deepcopy(server.data)
    apply_realm(
        kc,
        RealmOptions(
            "qe-example", connect_to_grid=True, organization_alias="qe-org", idp_alias="qe-idp"
        ),
    )
    assert "qe-org" in " ".join(plan_removal(kc, "qe-example", realm_only=False).actions)
    remove_realm(kc, "qe-example", realm_only=False)
    assert server.data == shared_before


def test_remove_preserves_reused_organization(environment: tuple[Server, Keycloak]) -> None:
    server, kc = environment
    org = {"id": "actual-generated-org-id", "alias": "qe-example", "enabled": True}
    server.data[SHARED + "/organizations"] = [org]
    links_path = SHARED + "/organizations/actual-generated-org-id/identity-providers"
    server.data[links_path] = []
    apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    remove_realm(kc, "qe-example", realm_only=False)
    assert server.data[SHARED + "/organizations"] == [org]
    assert server.data[links_path] == []
    assert COMPANY not in server.data


def test_unowned_provider_using_owned_realm_blocks_deletion(
    environment: tuple[Server, Keycloak],
) -> None:
    server, kc = environment
    apply_realm(kc, RealmOptions("qe-example"))
    server.data[SHARED + "/identity-provider/instances"].append(
        {"alias": "other", "config": {"issuer": BASE + "/realms/qe-example"}}
    )
    writes = len(server.writes)
    with pytest.raises(KeycloakError, match="unowned shared IdP"):
        remove_realm(kc, "qe-example", realm_only=False)
    assert len(server.writes) == writes
