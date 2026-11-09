"""U-CPA/P0/Partial CPA-GIT-13/RHAI-19925 onboarding support checks.

CPA-UI-11/P0/Partial/OQ-10 still needs real browser onboarding acceptance.
These tests verify utility ownership and lifecycle, not product acceptance.
"""

import copy
from unittest.mock import Mock

import pytest

from ai_grid_e2e.cli import parser
from ai_grid_e2e.keycloak.ownership import INVENTORY, OWNER
from ai_grid_e2e.keycloak.realm import RealmOptions, apply_realm
from ai_grid_e2e.keycloak.removal import plan_removal, remove_realm
from ai_grid_e2e.keycloak.transport import KeycloakError
from tests.support.fakes import COMPANY, SHARED
from tests.support.legacy_organizations import (
    RECEIPT,
    OrganizationOptions,
    apply_organization,
    plan_organization,
    plan_organization_removal,
    receipt,
    remove_organization,
)

ORG_PATH = SHARED + "/organizations/actual-generated-org-id"
OPTIONS = OrganizationOptions("qe-acme", realm="qe-example", domain="acme.test")


@pytest.fixture
def company(flat):
    server, kc = flat
    apply_realm(kc, RealmOptions("qe-example"))
    server.writes.clear()
    provider = Mock()
    provider.items.return_value = []
    return server, kc, provider


def test_organization_requires_existing_identity_source_and_never_creates_a_realm(flat):
    server, kc = flat
    with pytest.raises(KeycloakError, match="does not exist"):
        apply_organization(kc, OPTIONS)
    assert not server.writes
    with pytest.raises(KeycloakError, match="existing --realm"):
        OrganizationOptions("qe-org").validate()


def test_split_create_idempotence_and_independent_receipts(company):
    server, kc, _ = company
    realm_attributes = copy.deepcopy(server.data[COMPANY]["attributes"])
    preview = plan_organization(kc, OPTIONS)
    assert preview.actions and not server.writes
    assert all("Create company realm" not in a for a in preview.actions)
    result = apply_organization(kc, OPTIONS)
    assert result["organization"] == "qe-acme" and result["actions"] == []
    assert server.data[COMPANY]["attributes"] == realm_attributes
    assert RECEIPT in server.data[ORG_PATH]["attributes"]
    assert INVENTORY not in server.data[ORG_PATH]["attributes"]
    owned = receipt(server.data[ORG_PATH], "saas")
    assert owned["realm"] == "qe-example" and owned["owner"].startswith("organization:")
    count = len(server.writes)
    apply_organization(kc, OPTIONS)
    assert len(server.writes) == count
    assert all(path != "/admin/realms" for _, path, _ in server.writes)


def test_flat_mappers_bind_real_uuid_and_native_directory_grants(company):
    server, kc, _ = company
    apply_organization(kc, OPTIONS)
    mappers = server.data[SHARED + "/identity-provider/instances/qe-acme/mappers"]
    attributes = {m["config"].get("attribute"): m["config"].get("attribute.value") for m in mappers}
    assert attributes["maas_org_id"] == "actual-generated-org-id"
    assert attributes["maas_org_name"] == "qe-acme"
    upstream = server.data[COMPANY + "/clients/broker-id/protocol-mappers/models"]
    assert {m["config"]["claim.name"] for m in upstream} == {"groups", "roles"}
    assert server.data[ORG_PATH + "/identity-providers"][0]["organizationLinks"] == [
        {"autoMembership": True, "membershipType": "UNMANAGED"}
    ]


def test_removal_preserves_realm_and_its_users_and_is_repeatable(company):
    server, kc, provider = company
    apply_organization(kc, OPTIONS)
    realm = copy.deepcopy(server.data[COMPANY])
    server.data[COMPANY + "/users"] = [{"id": "unrelated-user"}]
    preview = plan_organization_removal(kc, provider, OPTIONS)
    assert preview.operations[-1][1] == ORG_PATH
    remove_organization(kc, provider, OPTIONS)
    assert server.data[COMPANY] == realm
    assert server.data[COMPANY + "/users"] == [{"id": "unrelated-user"}]
    assert ORG_PATH not in server.data
    assert not server.data[COMPANY + "/clients"]
    assert remove_organization(kc, provider, OPTIONS)["completed_actions"] == []
    # Only after the independent organization is removed can the owned realm be removed.
    remove_realm(kc, "qe-example", realm_only=True)
    assert COMPANY not in server.data and SHARED in server.data


@pytest.mark.parametrize("unmanaged", [False, True])
def test_realm_removal_never_cascades_and_blocks_on_connection(company, unmanaged):
    server, kc, _ = company
    apply_organization(kc, OPTIONS)
    server.writes.clear()
    with pytest.raises(KeycloakError, match="IdP still uses"):
        remove_realm(kc, "qe-example", realm_only=True, allow_unmanaged=unmanaged)
    assert not server.writes and ORG_PATH in server.data


def test_partial_connection_also_blocks_realm_deletion(company):
    server, kc, _ = company
    server.fail_path = COMPANY + "/clients"
    with pytest.raises(KeycloakError):
        apply_organization(kc, OPTIONS)
    assert ORG_PATH in server.data
    with pytest.raises(KeycloakError, match="organization still uses"):
        plan_removal(kc, "qe-example", realm_only=True)


@pytest.mark.parametrize("failure", ["broker", "idp", "mapper", "receipt", "membership"])
def test_partial_onboarding_can_retry_or_cleanup(company, failure):
    server, kc, provider = company
    server.fail_path = {
        "broker": COMPANY + "/clients",
        "idp": SHARED + "/identity-provider/instances",
        "mapper": SHARED + "/identity-provider/instances/qe-acme/mappers",
        "receipt": ORG_PATH,
        "membership": ORG_PATH + "/identity-providers/qe-acme",
    }[failure]
    with pytest.raises(KeycloakError):
        apply_organization(kc, OPTIONS)
    server.fail_path = None
    assert apply_organization(kc, OPTIONS)["actions"] == []
    assert remove_organization(kc, provider, OPTIONS)["actions"] == []
    assert COMPANY in server.data


def test_interrupted_cleanup_retains_receipt_and_retries(company):
    server, kc, provider = company
    apply_organization(kc, OPTIONS)
    server.fail_path = COMPANY + "/clients/broker-id"
    with pytest.raises(KeycloakError):
        remove_organization(kc, provider, OPTIONS)
    assert RECEIPT in server.data[ORG_PATH]["attributes"]
    server.fail_path = None
    assert remove_organization(kc, provider, OPTIONS)["actions"] == []


@pytest.mark.parametrize("dependency", ["members", "subscriptions", "roles"])
def test_dependencies_block_cleanup_before_writes(company, dependency):
    server, kc, provider = company
    apply_organization(kc, OPTIONS)
    if dependency == "members":
        server.data[ORG_PATH + "/members"] = [{"id": "member"}]
    elif dependency == "subscriptions":
        provider.items.return_value = [
            {"id": "plan", "spec": {"organization": {"id": "actual-generated-org-id"}}}
        ]
    else:
        server.data[COMPANY + "/clients/broker-id/roles/users/users"] = [{"id": "member"}]
    server.writes.clear()
    with pytest.raises(KeycloakError, match="members|subscriptions|assignments"):
        remove_organization(kc, provider, OPTIONS)
    assert not server.writes


def external_provider(server):
    server.data[SHARED + "/identity-provider/instances"].append(
        {
            "alias": "corporate",
            "providerId": "oidc",
            "enabled": True,
            "config": {"syncMode": "FORCE", "issuer": "https://corporate.example.test"},
        }
    )
    server.data[SHARED + "/identity-provider/instances/corporate"] = server.data[
        SHARED + "/identity-provider/instances"
    ][-1]
    server.data[SHARED + "/identity-provider/instances/corporate/mappers"] = []


def test_existing_external_idp_onboards_without_a_company_realm(flat):
    server, kc = flat
    external_provider(server)
    options = OrganizationOptions("qe-external", idp_alias="corporate")
    assert apply_organization(kc, options)["actions"] == []
    assert COMPANY not in server.data
    provider = Mock()
    provider.items.return_value = []
    remove_organization(kc, provider, options)
    assert SHARED + "/identity-provider/instances/corporate" in server.data
    assert server.data[SHARED + "/identity-provider/instances/corporate/mappers"] == []


def test_existing_idp_conflicting_org_claims_are_not_overwritten(flat):
    server, kc = flat
    external_provider(server)
    server.data[SHARED + "/identity-provider/instances/corporate/mappers"] = [
        {
            "name": "org",
            "identityProviderMapper": "hardcoded-attribute-idp-mapper",
            "config": {
                "attribute": "maas_org_id",
                "attribute.value": "another-org",
                "syncMode": "FORCE",
            },
        }
    ]
    with pytest.raises(KeycloakError, match="conflict|incompatible"):
        apply_organization(kc, OrganizationOptions("qe-external", idp_alias="corporate"))
    assert not server.writes


@pytest.mark.parametrize("flag", ["--connect-to-grid", "--organization-alias", "--idp-alias"])
def test_realm_cli_rejects_old_combined_workflow(flag):
    with pytest.raises(SystemExit):
        parser().parse_args(["create", "realm", "qe-example", flag])


def test_removal_without_inventory_requires_explicit_exception(company):
    server, kc, provider = company
    apply_organization(kc, OPTIONS)
    server.data[ORG_PATH]["attributes"] = {}
    with pytest.raises(KeycloakError, match="ownership inventory"):
        plan_organization_removal(kc, provider, OPTIONS)
    remove_organization(kc, provider, OPTIONS, allow_unmanaged=True)
    assert COMPANY in server.data
    assert SHARED + "/identity-provider/instances/qe-acme" in server.data


def test_invalid_receipt_does_not_permit_cleanup(company):
    server, kc, provider = company
    apply_organization(kc, OPTIONS)
    server.data[ORG_PATH]["attributes"][RECEIPT] = ["{}"]
    server.writes.clear()
    with pytest.raises(KeycloakError, match="Invalid organization"):
        remove_organization(kc, provider, OPTIONS, allow_unmanaged=True)
    assert not server.writes


def test_earlier_combined_inventory_migrates_cleanup_without_realm_deletion(flat):
    from tests.support.legacy_realm import apply_legacy_realm

    server, kc = flat
    apply_legacy_realm(kc, RealmOptions("qe-example", connect_to_grid=True))
    provider = Mock()
    provider.items.return_value = []
    result = remove_organization(kc, provider, OrganizationOptions("qe-example"))
    assert result["actions"] == [] and COMPANY in server.data and ORG_PATH not in server.data
    assert not server.data[COMPANY + "/clients"]
    remove_realm(kc, "qe-example")
    assert COMPANY not in server.data


def test_public_realm_creation_does_not_expose_combined_library_behavior(company):
    _, kc, _ = company
    with pytest.raises(KeycloakError, match="create organization"):
        apply_realm(kc, RealmOptions("qe-example", connect_to_grid=True))


def test_existing_organization_is_retained_after_added_connection_cleanup(company):
    server, kc, provider = company
    kc.api(
        SHARED + "/organizations",
        "POST",
        {
            "name": "qe-acme",
            "alias": "qe-acme",
            "enabled": True,
            "domains": [{"name": "acme.test"}],
            "attributes": {},
        },
    )
    apply_organization(kc, OPTIONS)
    assert receipt(server.data[ORG_PATH], "saas")["created_organization"] is False
    remove_organization(kc, provider, OPTIONS)
    assert ORG_PATH in server.data and COMPANY in server.data
    assert receipt(server.data[ORG_PATH], "saas")["cleaned"] is True
    assert remove_organization(kc, provider, OPTIONS)["completed_actions"] == []


def test_ldap_federation_is_preserved(company):
    server, kc, provider = company
    server.data[COMPANY + "/components"] = [
        {"providerId": "ldap", "config": {"connectionUrl": "ldaps://ldap.test"}}
    ]
    original = copy.deepcopy(server.data[COMPANY + "/components"])
    apply_organization(kc, OPTIONS)
    remove_organization(kc, provider, OPTIONS)
    assert server.data[COMPANY + "/components"] == original


def test_unverifiable_ownership_cannot_be_overridden(company):
    server, kc, provider = company
    apply_organization(kc, OPTIONS)
    server.data[ORG_PATH]["attributes"] = {OWNER: ["someone-else:1234"]}
    server.writes.clear()
    with pytest.raises(KeycloakError, match="ownership cannot be verified"):
        remove_organization(kc, provider, OPTIONS, allow_unmanaged=True)
    assert not server.writes


def test_unreadable_or_malformed_dependencies_block_removal(company):
    server, kc, provider = company
    apply_organization(kc, OPTIONS)
    provider.items.return_value = [{"id": "unknown"}]
    server.writes.clear()
    with pytest.raises(KeycloakError, match="cannot establish"):
        remove_organization(kc, provider, OPTIONS)
    assert not server.writes


def test_older_reused_realm_receipt_does_not_authorize_realm_deletion(company):
    from ai_grid_e2e.keycloak.ownership import encoded, new_inventory

    server, kc, _ = company
    server.data[COMPANY]["attributes"][INVENTORY] = encoded(
        new_inventory("qe-example", "saas", created=False)
    )
    with pytest.raises(KeycloakError, match="was reused"):
        remove_realm(kc, "qe-example")
    assert COMPANY in server.data
