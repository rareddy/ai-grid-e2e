"""CPA-GIT-13/P0/Partial/U-CPA (RHAI-19925) support; no live acceptance claim.

Native mapper fixture copied from GitOps nov4 1a88249, including main 6309914.
CPA-UI-11/P0/Partial/OQ-10 still requires browser acceptance.
"""

import copy
import json
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e.keycloak.groups import GroupOptions, apply_group
from ai_grid_e2e.keycloak.realm import RealmOptions
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.keycloak.users import UserOptions, apply_user, plan_user
from tests.support.fakes import COMPANY, SHARED
from tests.support.legacy_realm import apply_legacy_realm as apply_realm
from tests.support.legacy_realm import plan_connection as plan_realm
from tests.support.legacy_removal import remove_realm

# The provider appends a generated suffix; the fake numbers its creates.
FINAL = "qe-standard-000001"

FIXTURE = json.loads((Path(__file__).parents[1] / "fixtures/security-contract.json").read_text())


def connected(kc):
    apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    apply_group(kc, GroupOptions("qe-example", "research"))


def test_native_user_and_group_picker_work_without_shared_realm(flat):
    from ai_grid_e2e.keycloak.users import discover_user_groups, remove_user

    server, kc = flat
    connected(kc)
    for path in list(server.data):
        if path.startswith(SHARED):
            del server.data[path]
    server.requests.clear()
    options = UserOptions(
        "qe-example",
        "qe-bob",
        groups=("research",),
        roles=("admins",),
        organization_alias="acme-corp",
    )
    assert discover_user_groups(kc, options) == ("research",)
    preview = plan_user(kc, options).summary()
    assert "organization_id" not in preview
    result = apply_user(kc, options, password="private-pass")
    assert result["maas_groups"] == ["research"]
    assert result["maas_roles"] == ["admins"]
    assert apply_user(kc, options)["actions"] == []
    remove_user(kc, options)
    assert not any(path.startswith(SHARED) for _, path in server.requests)


@pytest.mark.parametrize("groups", [[], ["--group", "research"]])
def test_native_user_text_preview_without_organization(flat, monkeypatch, tmp_path, capsys, groups):
    from ai_grid_e2e.cli import main
    from tests.support.fakes import BASE

    server, _ = flat
    connected(flat[1])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "secret-admin-token")
    client_class = httpx.Client
    monkeypatch.setattr(
        "ai_grid_e2e.connections.httpx.Client",
        lambda **kwargs: client_class(**kwargs, transport=httpx.MockTransport(server.handle)),
    )
    server.requests.clear()
    server.writes.clear()
    assert (
        main(
            [
                "create",
                "user",
                "qe-bob",
                "--realm",
                "qe-example",
                "--url",
                BASE,
                "--role",
                "admins",
                *groups,
                "--dry-run",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "MaaS roles: admins" in output
    assert "MaaS organization:" not in output
    assert not server.writes
    assert not any(path.startswith(SHARED) for _, path in server.requests)


def test_empty_core_onboarding_creates_broker_owned_org_binding(flat):
    server, kc = flat
    options = RealmOptions("qe-example", connect_to_grid=True)
    preview = plan_realm(kc, options).summary()
    assert preview["identity_contract"] == "flat"
    assert not server.writes
    result = apply_realm(kc, options)
    assert result["identity_contract"] == "flat" and not result["actions"]
    upstream = server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"]
    assert {m["config"]["claim.name"] for m in upstream} == {"groups", "roles"}
    importers = server.data[SHARED + "/identity-provider/instances/qe-example/mappers"]
    binding = {
        m["config"]["attribute"]: m["config"]["attribute.value"]
        for m in importers
        if m["identityProviderMapper"] == "hardcoded-attribute-idp-mapper"
    }
    assert binding == {"maas_org_id": "actual-generated-org-id", "maas_org_name": "qe-example"}
    assert all(m["config"]["syncMode"] == "FORCE" for m in importers)
    for actual, expected in zip(upstream, FIXTURE["company_native_mappers"], strict=True):
        assert actual["protocolMapper"] == expected["protocolMapper"]
        assert {
            k: v for k, v in actual["config"].items() if not k.startswith("ai-grid-e2e.")
        } == expected["config"]
    assert [m["protocolMapper"] for m in upstream] == [
        "oidc-group-membership-mapper",
        "oidc-usermodel-client-role-mapper",
    ]
    assert server.data[SHARED + "/identity-provider/instances/qe-example"]["trustEmail"] is False
    assert {r["name"] for r in server.data[COMPANY + "/clients/broker-id/roles"]} == {
        "users",
        "admins",
    }
    assert server.data[COMPANY + "/users/profile"] == {"attributes": [{"name": "email"}]}
    count = len(server.writes)
    apply_realm(kc, options)
    assert len(server.writes) == count
    remove_realm(kc, options.name, realm_only=False)
    assert COMPANY not in server.data
    assert SHARED in server.data


def test_flat_user_plain_groups_and_roles_never_sends_org_identity(flat):
    server, kc = flat
    connected(kc)
    result = apply_user(
        kc,
        UserOptions("qe-example", "qe-bob", groups=("research",), roles=("admins",)),
        password="private-pass",
    )
    assert result["maas_groups"] == ["research"]
    assert result["maas_roles"] == ["admins"]
    assert result["identity_contract"] == "flat"
    user = server.data[COMPANY + "/users"][0]
    assert not any(
        k in user["attributes"]
        for k in ("maas_orgs_json", "maas_org_id", "maas_org_name", "maas_groups", "maas_roles")
    )
    assert [
        r["name"]
        for r in server.data[COMPANY + "/users/" + user["id"] + "/role-mappings/clients/broker-id"]
    ] == ["admins"]
    assert server.data[COMPANY + "/users/" + user["id"] + "/groups"][0]["name"] == "research"
    count = len(server.writes)
    apply_user(kc, UserOptions("qe-example", "qe-bob", groups=("research",), roles=("admins",)))
    assert len(server.writes) == count


def test_main_native_membership_mapper_supported_with_admin_edit_policy(flat):
    server, kc = flat
    connected(kc)
    server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"] = copy.deepcopy(
        FIXTURE["company_native_mappers"]
    )
    server.data[COMPANY + "/users/profile"] = {"unmanagedAttributePolicy": "ADMIN_EDIT"}
    result = plan_user(kc, UserOptions("qe-example", "qe-bob", groups=("research",)))
    assert result.summary()["maas_groups"] == ["research"]


@pytest.mark.parametrize(
    "change",
    [
        "org",
        "name",
        "foreign-importer",
        "legacy-upstream",
        "composite-role",
        "id-token",
        "foreign-role-client",
    ],
)
def test_flat_contract_conflicts_stop_before_writes(flat, change):
    server, kc = flat
    connected(kc)
    importers = server.data[SHARED + "/identity-provider/instances/qe-example/mappers"]
    if change in ("org", "name"):
        attribute = "maas_org_id" if change == "org" else "maas_org_name"
        next(m for m in importers if m["config"].get("attribute") == attribute)["config"][
            "attribute.value"
        ] = "foreign"
    elif change == "foreign-importer":
        importers.append(
            {
                "name": "spoof",
                "identityProviderMapper": "oidc-user-attribute-idp-mapper",
                "config": {"claim": "org_id", "user.attribute": "maas_org_id", "syncMode": "FORCE"},
            }
        )
    elif change == "legacy-upstream":
        server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"].append(
            {"name": "spoof", "config": {"claim.name": "org_id"}}
        )
    elif change == "foreign-role-client":
        server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"][1]["config"][
            "usermodel.clientRoleMapping.clientId"
        ] = "foreign-client"
    elif change == "composite-role":
        server.data[COMPANY + "/clients/broker-id/roles"][0]["composite"] = True
    else:
        server.data[SHARED + "/clients/portal/protocol-mappers/models"][0]["config"][
            "id.token.claim"
        ] = "false"
    server.writes.clear()
    with pytest.raises(KeycloakError):
        apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    assert not server.writes
    if change in ("legacy-upstream", "composite-role", "foreign-role-client"):
        with pytest.raises(KeycloakError):
            apply_user(
                kc,
                UserOptions("qe-example", "qe-bob", groups=("research",)),
                password="private-pass",
            )
        assert not server.writes
    else:
        server.requests.clear()
        result = apply_user(
            kc, UserOptions("qe-example", "qe-bob", groups=("research",)), password="private-pass"
        )
        assert result["maas_groups"] == ["research"]
        assert not any(path.startswith(SHARED) for _, path in server.requests)


def test_flat_rejects_legacy_user_attributes_and_undefined_groups(flat):
    server, kc = flat
    connected(kc)
    with pytest.raises(KeycloakError, match="definitions"):
        apply_user(
            kc, UserOptions("qe-example", "qe-bob", groups=("undefined",)), password="private-pass"
        )
    apply_user(
        kc, UserOptions("qe-example", "qe-bob", groups=("research",)), password="private-pass"
    )
    server.data[COMPANY + "/users"][0]["attributes"]["maas_orgs_json"] = [
        '[{"organization_id":"old"}]'
    ]
    server.writes.clear()
    with pytest.raises(KeycloakError, match="migration"):
        apply_user(kc, UserOptions("qe-example", "qe-bob", groups=("research",)))
    assert not server.writes


def test_flat_token_groups_keep_organization_qualified_policy_subjects(flat):
    from ai_grid_e2e.provider import Provider
    from ai_grid_e2e.subscriptions import SubscriptionOptions, apply_subscription
    from tests.support.fakes import PROVIDER_URL, ProviderServer

    _, kc = flat
    connected(kc)
    backend = ProviderServer()
    with httpx.Client(base_url=PROVIDER_URL, transport=httpx.MockTransport(backend.handle)) as http:
        result = apply_subscription(
            Provider(http, "private-provider-token"),
            SubscriptionOptions(
                "qe-standard",
                "qe-example",
                groups=("research",),
                models=("opt-125m",),
                token_limit=1000,
                window="1m",
            ),
        )
    assert result["identity_contract"] == "flat"
    assert result["maas_groups"] == ["research"]
    assert result["policy_groups"] == ["actual-generated-org-id/research"]
    assert backend.policies[FINAL + "-policy"]["subjectGroups"] == [
        "actual-generated-org-id/research"
    ]


def test_flat_binding_cannot_be_combined_with_legacy_shared_contract(flat):
    from tests.support.fakes import Server

    server, kc = flat
    connected(kc)
    legacy = Server()
    server.data[SHARED + "/clients/portal/protocol-mappers/models"] = legacy.data[
        SHARED + "/clients/portal/protocol-mappers/models"
    ]
    server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"] = []
    server.writes.clear()
    with pytest.raises(KeycloakError, match="conflict"):
        apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    assert not server.writes


def test_native_group_mapper_with_full_paths_is_rejected(flat):
    server, kc = flat
    connected(kc)
    mappers = copy.deepcopy(FIXTURE["company_native_mappers"])
    mappers[0]["config"]["full.path"] = "true"
    server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"] = mappers
    server.writes.clear()
    with pytest.raises(KeycloakError, match="Conflicting mapper"):
        apply_user(
            kc, UserOptions("qe-example", "qe-bob", groups=("research",)), password="private-pass"
        )
    assert not server.writes


@pytest.mark.parametrize("policy", [None, "DISABLED", "ENABLED", "ADMIN_VIEW"])
def test_native_user_does_not_require_shared_profile_policy(flat, policy):
    from ai_grid_e2e.keycloak.realm import verify_shared_profile

    server, kc = flat
    connected(kc)
    server.data[SHARED + "/users/profile"] = (
        {} if policy is None else {"unmanagedAttributePolicy": policy}
    )
    server.writes.clear()
    server.requests.clear()
    result = apply_user(
        kc, UserOptions("qe-example", "qe-bob", groups=("research",)), password="private-pass"
    )
    assert result["maas_groups"] == ["research"]
    assert not any(path.startswith(SHARED) for _, path in server.requests)
    server.writes.clear()
    # Explicit platform-contract validation remains separate from local provisioning.
    with pytest.raises(KeycloakError, match="admin-only") as exc:
        verify_shared_profile(kc, "saas")
    assert "saas" in str(exc.value)
    assert "maas_org_id" in str(exc.value)
    assert "Contact platform engineering" in str(exc.value)
    assert "company administrators should not change the shared realm" in str(exc.value)
    assert "unmanagedAttributePolicy" in str(exc.value)
    assert "docs/users.md#shared-realm-prerequisite" in str(exc.value)
    assert not server.writes


def test_native_onboarding_and_cleanup_preserve_reused_company_profile(flat):
    """CPA-GIT-13/P0/Partial/U-CPA: support checks, not a live onboarding result."""
    server, kc = flat
    original = {
        "unmanagedAttributePolicy": "ADMIN_EDIT",
        "attributes": [{"name": "email"}],
    }
    server.data[COMPANY] = {"realm": "qe-example", "enabled": True}
    server.data[COMPANY + "/clients"] = []
    server.data[COMPANY + "/users/profile"] = copy.deepcopy(original)
    options = RealmOptions("qe-example", connect_to_grid=True)
    assert plan_realm(kc, options).actions
    assert not server.writes
    apply_realm(kc, options)
    assert server.data[COMPANY + "/users/profile"] == original
    writes = len(server.writes)
    apply_realm(kc, options)
    assert len(server.writes) == writes
    remove_realm(kc, options.name, realm_only=False)
    assert server.data[COMPANY + "/users/profile"] == original
    assert not server.data[SHARED + "/organizations"]
    assert len(server.data[SHARED + "/identity-provider/instances"]) == 1
    assert not plan_realm(kc, RealmOptions("qe-example")).actions


@pytest.mark.parametrize("setting", ["hidden", "sync", "scopes", "email", "profile", "implicit"])
def test_realm_rejects_incomplete_existing_login_settings_before_writes(flat, setting):
    server, kc = flat
    options = RealmOptions("qe-example", connect_to_grid=True)
    apply_realm(kc, options)
    provider = server.data[SHARED + "/identity-provider/instances/qe-example"]
    if setting == "hidden":
        provider["hideOnLoginPage"] = True
    elif setting == "sync":
        provider["config"]["syncMode"] = "IMPORT"
    elif setting == "scopes":
        provider["config"]["defaultScope"] = "openid"
    elif setting == "implicit":
        server.data[COMPANY + "/clients/broker-id"]["implicitFlowEnabled"] = True
    else:
        scopes = server.data[COMPANY + "/clients/broker-id/default-client-scopes"]
        scopes[:] = [scope for scope in scopes if scope["name"] != setting]
    server.writes.clear()
    with pytest.raises(KeycloakError, match="incompatible|default client scopes"):
        apply_realm(kc, options)
    assert not server.writes


def test_native_grants_are_additive_without_password_or_attribute_copies(flat):
    server, kc = flat
    connected(kc)
    first = apply_user(
        kc, UserOptions("qe-example", "qe-bob", groups=("research",)), password="initial"
    )
    user_path = COMPANY + "/users/" + first["user_id"]
    before = copy.deepcopy(server.data[user_path])
    server.writes.clear()
    result = apply_user(kc, UserOptions("qe-example", "qe-bob", roles=("admins",)))
    assert result["user_id"] == first["user_id"]
    assert result["maas_roles"] == ["admins", "users"]
    assert result["maas_groups"] == ["research"]
    assert server.data[user_path] == before
    assert len(server.writes) == 1
    assert server.writes[0][:2] == ("POST", user_path + "/role-mappings/clients/broker-id")


@pytest.mark.parametrize("fixture", ["company_attribute_mappers", "company_membership_mappers"])
def test_attribute_transport_requires_explicit_migration_without_writes(flat, fixture):
    server, kc = flat
    connected(kc)
    server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"] = copy.deepcopy(
        FIXTURE[fixture]
    )
    server.writes.clear()
    with pytest.raises(KeycloakError, match="Conflicting mapper"):
        apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    with pytest.raises(KeycloakError, match="Conflicting mapper"):
        apply_user(kc, UserOptions("qe-example", "qe-bob", roles=("users",)), password="unused")
    assert not server.writes


def test_native_group_picker_uses_unique_leaf_names(flat):
    from ai_grid_e2e.keycloak.users import discover_user_groups

    server, kc = flat
    connected(kc)
    apply_group(kc, GroupOptions("qe-example", "team"))
    apply_group(kc, GroupOptions("qe-example", "team/science"))
    assert discover_user_groups(kc, UserOptions("qe-example", "qe-bob")) == (
        "research",
        "science",
        "team",
    )
    result = apply_user(
        kc, UserOptions("qe-example", "qe-bob", groups=("science",)), password="initial"
    )
    assert result["maas_groups"] == ["science"]
    apply_group(kc, GroupOptions("qe-example", "other"))
    apply_group(kc, GroupOptions("qe-example", "other/science"))
    server.writes.clear()
    with pytest.raises(KeycloakError, match="same MaaS group name"):
        discover_user_groups(kc, UserOptions("qe-example", "qe-bob"))
    assert not server.writes


def test_restricted_role_scope_must_allow_broker_roles(flat):
    server, kc = flat
    connected(kc)
    server.data[COMPANY + "/clients/broker-id"]["fullScopeAllowed"] = False
    path = COMPANY + "/clients/broker-id/scope-mappings/clients/broker-id/composite"
    server.data[path] = []
    server.writes.clear()
    with pytest.raises(KeycloakError, match="Full Scope Allowed"):
        apply_user(kc, UserOptions("qe-example", "qe-bob", roles=("admins",)), password="unused")
    assert not server.writes
    server.data[path] = copy.deepcopy(server.data[COMPANY + "/clients/broker-id/roles"])
    result = apply_user(
        kc, UserOptions("qe-example", "qe-bob", roles=("admins",)), password="initial"
    )
    assert result["maas_roles"] == ["admins"]


def test_email_trust_is_explicit_and_existing_choice_is_preserved(flat):
    server, kc = flat
    options = RealmOptions("qe-example", connect_to_grid=True, trust_email=True)
    assert plan_realm(kc, options).summary()["trust_email"] is True
    apply_realm(kc, options)
    assert server.data[SHARED + "/identity-provider/instances/qe-example"]["trustEmail"] is True
    server.writes.clear()
    assert not plan_realm(kc, RealmOptions("qe-example", connect_to_grid=True)).actions
    with pytest.raises(KeycloakError, match="incompatible"):
        apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True, trust_email=False))
    assert not server.writes


def test_cleanup_of_reused_client_removes_only_added_unassigned_roles(flat):
    from ai_grid_e2e.keycloak.ownership import INVENTORY, OWNER

    server, kc = flat
    connected(kc)
    receipt = json.loads(server.data[COMPANY]["attributes"][INVENTORY])
    receipt["created_realm"] = False
    server.data[COMPANY]["attributes"][INVENTORY] = json.dumps(receipt)
    server.data[COMPANY + "/clients/broker-id"]["attributes"].pop(OWNER)
    roles_path = COMPANY + "/clients/broker-id/roles"
    reused_role = {"id": "unrelated", "name": "unrelated", "clientRole": True}
    server.data[roles_path].append(reused_role)
    before = copy.deepcopy(server.data[COMPANY + "/users/profile"])
    remove_realm(kc, "qe-example", realm_only=False)
    assert server.data[roles_path] == [reused_role]
    assert server.data[COMPANY + "/users/profile"] == before
    assert COMPANY in server.data and SHARED in server.data


def test_cleanup_blocks_added_roles_with_assignments(flat):
    from ai_grid_e2e.keycloak.ownership import INVENTORY, OWNER

    server, kc = flat
    connected(kc)
    apply_user(kc, UserOptions("qe-example", "qe-bob", roles=("admins",)), password="initial")
    receipt = json.loads(server.data[COMPANY]["attributes"][INVENTORY])
    receipt["created_realm"] = False
    server.data[COMPANY]["attributes"][INVENTORY] = json.dumps(receipt)
    server.data[COMPANY + "/clients/broker-id"]["attributes"].pop(OWNER)
    server.writes.clear()
    with pytest.raises(KeycloakError, match="role has assignments"):
        remove_realm(kc, "qe-example", realm_only=False)
    assert not server.writes


def test_flat_broker_accepts_backend_username_and_profile_mappers(flat):
    """ai-grid-provider-backend PR #86 (7e848ea) adds two broker mappers per tenant IdP.

    A generated local username (`${UUID}`, LOCAL, IMPORT) and the upstream
    `preferred_username` copied into `maas_preferred_username`. Neither carries
    organization identity, so company-side checks and group discovery must accept them.
    """
    from ai_grid_e2e.keycloak.subscription_groups import discover_subscription_groups

    server, kc = flat
    connected(kc)
    importers = server.data[SHARED + "/identity-provider/instances/qe-example/mappers"]
    importers += [
        {
            "name": "AI Grid local username",
            "identityProviderAlias": "qe-example",
            "identityProviderMapper": "oidc-username-idp-mapper",
            "config": {"template": "${UUID}", "target": "LOCAL", "syncMode": "IMPORT"},
        },
        {
            "name": "AI Grid preferred username",
            "identityProviderAlias": "qe-example",
            "identityProviderMapper": "oidc-user-attribute-idp-mapper",
            "config": {
                "claim": "preferred_username",
                "user.attribute": "maas_preferred_username",
                "syncMode": "FORCE",
            },
        },
    ]
    server.writes.clear()
    result = discover_subscription_groups(
        kc, {"id": "actual-generated-org-id", "name": "qe-example"}
    )
    assert result["identity_contract"] == "flat"
    assert result["realm"] == "qe-example"
    assert "research" in result["groups"]
    created = apply_user(
        kc, UserOptions("qe-example", "qe-bob", groups=("research",)), password="private-pass"
    )
    assert created["maas_groups"] == ["research"]
    assert not any(write[1].startswith(SHARED) for write in server.writes)
