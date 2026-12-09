"""CPA-GIT-13/P0/Partial/U-CPA (RHAI-19925) support; no live acceptance claim.

Native mapper fixture copied from GitOps nov4 1a88249, including main 6309914.
CPA-UI-11/P0/Partial/OQ-10 still requires browser acceptance.
"""

import copy
import json
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e.keycloak.company import apply_company_realm
from ai_grid_e2e.keycloak.groups import GroupOptions, apply_group
from ai_grid_e2e.keycloak.realm import RealmOptions
from ai_grid_e2e.keycloak.subscription_groups import discover_subscription_groups
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.keycloak.users import UserOptions, apply_user, plan_user
from tests.support.fakes import (
    BASE,
    COMPANY,
    IMPORTERS,
    SHARED,
    onboard_organization,
)
from tests.support.fakes import (
    ORGANIZATION as ORG,
)

# The provider appends a generated suffix; the fake numbers its creates.
FINAL = "qe-standard-000001"

FIXTURE = json.loads((Path(__file__).parents[1] / "fixtures/security-contract.json").read_text())


@pytest.fixture
def native(users):
    """The native company realm with a ``research`` directory group."""
    apply_group(users[1], GroupOptions("qe-example", "research"))
    users[0].writes.clear()
    return users


def test_native_user_and_group_picker_work_without_shared_realm(native):
    from ai_grid_e2e.keycloak.users import discover_user_groups, remove_user

    server, kc = native
    for path in list(server.data):
        if path.startswith(SHARED):
            del server.data[path]
    apply_group(kc, GroupOptions("qe-example", "admins"))
    server.requests.clear()
    options = UserOptions("qe-example", "qe-bob", groups=("research", "admins"))
    assert discover_user_groups(kc, options) == ("admins", "research")
    preview = plan_user(kc, options).summary()
    assert "organization_id" not in preview
    result = apply_user(kc, options, password="private-pass")
    assert result["maas_groups"] == ["admins", "research"]
    assert result["maas_roles"] == ["admins"]
    assert apply_user(kc, options)["actions"] == []
    remove_user(kc, options)
    assert not any(path.startswith(SHARED) for _, path in server.requests)


@pytest.mark.parametrize(
    "groups", [["--group", "admins"], ["--group", "admins", "--group", "research"]]
)
def test_native_user_text_preview_without_organization(
    native, monkeypatch, tmp_path, capsys, groups
):
    from ai_grid_e2e.cli import main

    server, kc = native
    apply_group(kc, GroupOptions("qe-example", "admins"))
    server.writes.clear()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_KEYCLOAK_TOKEN", "secret-admin-token")
    client_class = httpx.Client
    monkeypatch.setattr(
        "ai_grid_e2e.connections.httpx.Client",
        lambda **kwargs: client_class(**kwargs, transport=httpx.MockTransport(server.handle)),
    )
    server.requests.clear()
    args = ["create", "user", "qe-bob", "--realm", "qe-example", "--url", BASE]
    assert main([*args, *groups, "--dry-run"]) == 0
    assert "MaaS roles: admins" in capsys.readouterr().out
    assert not server.writes
    assert not any(path.startswith(SHARED) for _, path in server.requests)


def test_native_broker_mappers_match_gitops(native):
    server, _ = native
    upstream = server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"]
    for actual, expected in zip(upstream, FIXTURE["company_native_mappers"], strict=True):
        assert actual["protocolMapper"] == expected["protocolMapper"]
        # Keycloak drops an empty role prefix when it stores the mapper.
        config = {"usermodel.clientRoleMapping.rolePrefix": "", **actual["config"]}
        if "usermodel.clientRoleMapping.rolePrefix" not in expected["config"]:
            del config["usermodel.clientRoleMapping.rolePrefix"]
        assert {k: v for k, v in config.items() if not k.startswith("ai-grid-e2e.")} == expected[
            "config"
        ]
    assert {r["name"] for r in server.data[COMPANY + "/clients/broker-id/roles"]} == {
        "users",
        "admins",
    }


def test_user_gets_plain_groups_and_roles_without_attributes(native):
    server, kc = native
    apply_group(kc, GroupOptions("qe-example", "admins"))
    options = UserOptions("qe-example", "qe-bob", groups=("research", "admins"))
    result = apply_user(kc, options, password="private-pass")
    assert result["maas_groups"] == ["admins", "research"]
    assert result["maas_roles"] == ["admins"]
    user = server.data[COMPANY + "/users"][0]
    assert not user.get("attributes", {}).keys() - {"ag_user_owner"}
    # The admins role comes from the group; nothing is mapped onto the user directly.
    roles = COMPANY + "/users/" + user["id"] + "/role-mappings/clients/broker-id"
    assert server.data.get(roles, []) == []
    joined = server.data[COMPANY + "/users/" + user["id"] + "/groups"]
    assert {g["name"] for g in joined} == {"research", "admins"}
    count = len(server.writes)
    apply_user(kc, options)
    assert len(server.writes) == count


def test_main_native_membership_mapper_supported_with_admin_edit_policy(native):
    server, kc = native
    server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"] = copy.deepcopy(
        FIXTURE["company_native_mappers"]
    )
    server.data[COMPANY + "/users/profile"] = {"unmanagedAttributePolicy": "ADMIN_EDIT"}
    result = plan_user(kc, UserOptions("qe-example", "qe-bob", groups=("research",)))
    assert result.summary()["maas_groups"] == ["research"]


@pytest.mark.parametrize("change", ["org-claim", "composite-role", "foreign-role-client"])
def test_broker_conflicts_stop_user_writes(native, change):
    server, kc = native
    mappers = server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"]
    if change == "org-claim":
        mappers.append({"name": "spoof", "config": {"claim.name": "org_id"}})
    elif change == "foreign-role-client":
        mappers[1]["config"]["usermodel.clientRoleMapping.clientId"] = "foreign-client"
    else:
        server.data[COMPANY + "/clients/broker-id/roles"][0]["composite"] = True
    with pytest.raises(KeycloakError):
        apply_user(
            kc, UserOptions("qe-example", "qe-bob", groups=("research",)), password="private-pass"
        )
    assert not server.writes


def test_undefined_groups_are_refused(native):
    server, kc = native
    with pytest.raises(KeycloakError, match="definitions"):
        apply_user(
            kc, UserOptions("qe-example", "qe-bob", groups=("undefined",)), password="private-pass"
        )
    assert not server.writes


def test_token_groups_keep_organization_qualified_policy_subjects():
    from ai_grid_e2e.provider import Provider
    from ai_grid_e2e.subscriptions import SubscriptionOptions, apply_subscription
    from tests.support.fakes import PROVIDER_URL, ProviderServer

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
    assert result["maas_groups"] == ["research"]
    assert result["policy_groups"] == ["actual-generated-org-id/research"]
    assert backend.policies[FINAL + "-policy"]["subjectGroups"] == [
        "actual-generated-org-id/research"
    ]


def test_native_group_mapper_with_full_paths_is_rejected(native):
    server, kc = native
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
def test_native_user_does_not_require_shared_profile_policy(native, policy):
    from ai_grid_e2e.keycloak.realm import verify_shared_profile

    server, kc = native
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
    assert "docs/dev/shared-idp-profile-gap.md" in str(exc.value)
    assert not server.writes


def test_native_grants_are_additive_without_password_or_attribute_copies(native):
    server, kc = native
    apply_group(kc, GroupOptions("qe-example", "admins"))
    first = apply_user(
        kc, UserOptions("qe-example", "qe-bob", groups=("research",)), password="initial"
    )
    assert first["maas_roles"] == []
    user_path = COMPANY + "/users/" + first["user_id"]
    before = copy.deepcopy(server.data[user_path])
    server.writes.clear()
    result = apply_user(kc, UserOptions("qe-example", "qe-bob", groups=("admins",)))
    assert result["user_id"] == first["user_id"]
    assert result["maas_roles"] == ["admins"]
    assert result["maas_groups"] == ["admins", "research"]
    assert server.data[user_path] == before
    assert len(server.writes) == 1
    assert server.writes[0][:2] == ("PUT", user_path + "/groups/" + "group-2")


def test_native_group_picker_uses_unique_leaf_names(native):
    from ai_grid_e2e.keycloak.users import discover_user_groups

    server, kc = native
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


def test_restricted_role_scope_must_allow_broker_roles(native):
    server, kc = native
    server.data[COMPANY + "/clients/broker-id"]["fullScopeAllowed"] = False
    path = COMPANY + "/clients/broker-id/scope-mappings/clients/broker-id/composite"
    server.data[path] = []
    apply_group(kc, GroupOptions("qe-example", "admins"))
    server.writes.clear()
    options = UserOptions("qe-example", "qe-bob", groups=("admins",))
    with pytest.raises(KeycloakError, match="Full Scope Allowed"):
        apply_user(kc, options, password="unused")
    assert not server.writes
    server.data[path] = copy.deepcopy(server.data[COMPANY + "/clients/broker-id/roles"])
    result = apply_user(kc, options, password="initial")
    assert result["maas_roles"] == ["admins"]


def test_reused_company_profile_is_preserved(users):
    """CPA-GIT-13/P0/Partial/U-CPA: support checks, not a live onboarding result."""
    server, kc = users
    original = {"unmanagedAttributePolicy": "ADMIN_EDIT", "attributes": [{"name": "email"}]}
    server.data[COMPANY + "/users/profile"] = copy.deepcopy(original)
    writes = len(server.writes)
    apply_company_realm(kc, RealmOptions("qe-example"), groups=())
    assert server.data[COMPANY + "/users/profile"] == original
    assert len(server.writes) == writes


@pytest.mark.parametrize("setting", ["email", "profile", "implicit"])
def test_realm_rejects_incomplete_existing_broker_before_writes(users, setting):
    server, kc = users
    if setting == "implicit":
        server.data[COMPANY + "/clients/broker-id"]["implicitFlowEnabled"] = True
    else:
        scopes = server.data[COMPANY + "/clients/broker-id/default-client-scopes"]
        scopes[:] = [scope for scope in scopes if scope["name"] != setting]
    with pytest.raises(KeycloakError, match="incompatible|default client scopes"):
        apply_company_realm(kc, RealmOptions("qe-example"), groups=())
    assert not server.writes


@pytest.mark.parametrize("fixture", ["company_attribute_mappers", "company_membership_mappers"])
def test_attribute_transport_is_refused_without_writes(users, fixture):
    server, kc = users
    server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"] = copy.deepcopy(
        FIXTURE[fixture]
    )
    with pytest.raises(KeycloakError, match="Conflicting mapper"):
        apply_company_realm(kc, RealmOptions("qe-example"), groups=())
    with pytest.raises(KeycloakError, match="Conflicting mapper"):
        apply_user(kc, UserOptions("qe-example", "qe-bob", groups=("users",)), password="unused")
    assert not server.writes


@pytest.mark.parametrize("change", ["org", "name", "foreign-importer", "missing-importer"])
def test_subscription_discovery_refuses_foreign_importers(native, change):
    server, kc = native
    onboard_organization(server)
    importers = server.data[IMPORTERS]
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
    else:
        importers.pop()
    with pytest.raises(KeycloakError):
        discover_subscription_groups(kc, ORG)
    assert not server.writes


def test_subscription_discovery_accepts_backend_username_and_profile_mappers(native):
    """ai-grid-provider-backend PR #86 (7e848ea) adds two broker mappers per tenant IdP.

    A generated local username (`${UUID}`, LOCAL, IMPORT) and the upstream
    `preferred_username` copied into `maas_preferred_username`. Neither carries
    organization identity, so group discovery must accept them.
    """
    server, kc = native
    onboard_organization(server)
    server.data[IMPORTERS] += [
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
    result = discover_subscription_groups(kc, ORG)
    assert result["realm"] == "qe-example"
    assert list(result["groups"]) == ["research"]
    assert not server.writes
