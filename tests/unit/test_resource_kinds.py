"""Resource kind descriptors stay consistent with the parser and drive patch policy."""

import argparse
import copy

import pytest

from ai_grid_e2e.cli import parser
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.patching import prepare
from ai_grid_e2e.provider_resources import patch_resource, plan_patch
from ai_grid_e2e.resource_kinds import KINDS, ResourceKind, by_kind, by_name, by_service


def commands(verb):
    verbs = next(a for a in parser()._actions if isinstance(a, argparse._SubParsersAction))
    sub = next(a for a in verbs.choices[verb]._actions if isinstance(a, argparse._SubParsersAction))
    return sub.choices


@pytest.mark.parametrize("kind", KINDS, ids=lambda kind: kind.kind)
def test_every_document_verb_has_a_command_with_the_mapped_options(kind):
    for verb in kind.verbs:
        assert kind.name in commands(verb), (verb, kind.name)
    for verb in kind.verbs & {"create", "deploy"}:
        options = {action.dest for action in commands(verb)[kind.name]._actions}
        assert set(kind.spec.values()) <= options
        assert set(kind.metadata) <= options
        assert set(kind.empty_lists.values()) <= options
    if "get" in kind.verbs:
        assert kind.plural in commands("get")


def test_lookups_cover_each_kind_once():
    assert all(by_kind(kind.kind) is kind and by_name(kind.name) is kind for kind in KINDS)
    assert len({kind.kind for kind in KINDS}) == len({kind.name for kind in KINDS}) == len(KINDS)
    services = [kind.service for kind in KINDS if kind.service]
    assert len(services) == len(set(services))
    assert all(by_service(kind.service) is kind for kind in KINDS if kind.service)
    with pytest.raises(AgError):
        by_service("Unknown")


def test_descriptor_policy_cannot_be_modified_through_mappings_or_original_inputs():
    fields = {"metadata": {"name"}}
    requires = {"create": ["metadata.name"]}
    spec = {"domains": "domain"}
    kind = ResourceKind(
        "Example", "example", "examples", patchable=fields, requires=requires, spec=spec
    )
    fields["metadata"].add("version")
    requires["create"].clear()
    spec["unsafe"] = "apply"
    assert kind.patchable["metadata"] == frozenset({"name"})
    assert kind.required("create") == ("metadata.name",)
    assert dict(kind.spec) == {"domains": "domain"}
    for mapping in (kind.spec, kind.requires, kind.empty_lists, kind.patchable):
        with pytest.raises(TypeError):
            mapping["unsafe"] = "value"


def test_patchable_kinds_have_a_provider_service():
    assert all(kind.service for kind in KINDS if kind.patchable)


def test_separately_patched_fields_are_refused_together():
    with pytest.raises(AgError, match="Patch replicas or scaling separately"):
        prepare(
            by_service("Models"),
            {"metadata": {"version": 1}},
            {"spec": {"replicas": 2, "scaling": {}}},
        )


class Catalog:
    """Just enough provider catalog for descriptor-driven patch planning."""

    base = "https://cpa.test"

    def __init__(self, items):
        self.items_by_service = items

    def items(self, service):
        return copy.deepcopy(self.items_by_service[service])

    def call(self, service, procedure, payload, optional=False):
        match = [i for i in self.items_by_service[service] if i["id"] == payload["id"]]
        return {"object": copy.deepcopy(match[0])} if match else None


ORGANIZATION = {"id": "uuid-1", "metadata": {"name": "qe-acme", "version": 2}, "spec": {}}


@pytest.mark.parametrize("new_name", ["saas", "main", "grid-tenant-7", "Bad_Name"])
def test_renaming_into_a_protected_or_invalid_name_is_refused(new_name):
    provider = Catalog({"Tenants": [ORGANIZATION]})
    with pytest.raises(AgError):
        plan_patch(provider, "Tenants", "qe-acme", {"metadata": {"name": new_name}})


def test_patch_without_name_change_skips_name_rule_and_keeps_name():
    provider = Catalog({"Tenants": [ORGANIZATION]})
    plan = plan_patch(provider, "Tenants", "qe-acme", {"spec": {"domains": ["acme.test"]}})
    assert plan.mask == "spec.domains"
    assert plan.updated["metadata"]["name"] == "qe-acme" and not plan.disruptive


def test_unpatchable_kinds_are_refused():
    with pytest.raises(AgError):
        plan_patch(Catalog({}), "Unknown", "x", {"spec": {}})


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
SECRET_PATCH = {"spec": {"identityProvider": {"config": {"clientSecretSecretName": "qe-v2"}}}}


def organization_with(identity=None):
    spec = {"domains": ["acme.test"]}
    if identity:
        spec["identityProvider"] = copy.deepcopy(identity)
    return {"id": "uuid-1", "metadata": {"name": "qe-acme", "version": 2}, "spec": spec}


def test_identity_provider_patch_merges_into_stored_idp_and_warns():
    provider = Catalog({"Tenants": [organization_with(IDP)]})
    plan = plan_patch(provider, "Tenants", "qe-acme", SECRET_PATCH)
    assert plan.mask == "spec.identityProvider" and not plan.disruptive
    expected = copy.deepcopy(IDP)
    expected["config"]["clientSecretSecretName"] = "qe-v2"
    assert plan.updated["spec"]["identityProvider"] == expected
    assert plan.updated["spec"]["domains"] == ["acme.test"]
    assert plan.warnings and "every member" in plan.warnings[0]


def test_identity_provider_patch_keeps_stored_fields_as_read():
    """Fields CPA returns are sent back untouched: neither allowlisted nor defaulted."""
    stored = copy.deepcopy(IDP)
    stored["config"]["serverAddedField"] = "kept"
    del stored["config"]["defaultScopes"]
    provider = Catalog({"Tenants": [organization_with(stored)]})
    saved = plan_patch(provider, "Tenants", "qe-acme", SECRET_PATCH).updated["spec"]
    assert saved["identityProvider"]["config"]["serverAddedField"] == "kept"
    assert "defaultScopes" not in saved["identityProvider"]["config"]


def test_identity_provider_can_be_added_with_cpa_defaults():
    provider = Catalog({"Tenants": [organization_with()]})
    added = copy.deepcopy(IDP)
    for key in ("title", "enabled"):
        added.pop(key)
    for key in ("defaultScopes", "validateSignature"):
        added["config"].pop(key)
    plan = plan_patch(provider, "Tenants", "qe-acme", {"spec": {"identityProvider": added}})
    assert plan.updated["spec"]["identityProvider"] == IDP


def test_domain_patch_has_no_identity_provider_warning():
    provider = Catalog({"Tenants": [organization_with(IDP)]})
    plan = plan_patch(provider, "Tenants", "qe-acme", {"spec": {"domains": ["acme.test"]}})
    assert plan.warnings == ()


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        (None, "cannot be removed"),
        ({"config": {"issuer": "http://kc.test/realms/qe-acme"}}, "HTTPS"),
        ({"config": {"clientSecret": "value"}}, "never secret values"),
        ({"alias": "other"}, "never secret values"),
        ({"config": {"tokenUrl": None}}, "requires tokenUrl"),
    ],
)
def test_invalid_identity_provider_patches_are_refused_before_update(patch, message):
    provider = Catalog({"Tenants": [organization_with(IDP)]})
    with pytest.raises(AgError, match=message):
        plan_patch(provider, "Tenants", "qe-acme", {"spec": {"identityProvider": patch}})


def test_adding_an_incomplete_identity_provider_is_refused():
    provider = Catalog({"Tenants": [organization_with()]})
    patch = {"spec": {"identityProvider": {"config": {"clientId": "saas-broker"}}}}
    with pytest.raises(AgError, match="requires clientSecretSecretName"):
        plan_patch(provider, "Tenants", "qe-acme", patch)


class NormalizingCatalog(Catalog):
    """Model CPA write normalization, independently of the utility normalizer."""

    def call(self, service, procedure, payload, optional=False):
        if procedure != "Update":
            return super().call(service, procedure, payload, optional)
        saved = copy.deepcopy(payload["object"])
        identity = saved["spec"]["identityProvider"]
        identity["title"] = (identity.get("title") or "").strip() or "qe-acme"
        identity.setdefault("enabled", True)
        config = identity["config"]
        for field, value in config.items():
            if isinstance(value, str):
                config[field] = value.strip()
        config["defaultScopes"] = config.get("defaultScopes") or "openid profile email"
        config.setdefault("validateSignature", True)
        saved["metadata"]["version"] += 1
        self.items_by_service[service] = [saved]
        return {"object": copy.deepcopy(saved)}


@pytest.mark.parametrize(
    "patch",
    [
        {"title": None},
        {"enabled": None},
        {"config": {"defaultScopes": None}},
        {"config": {"validateSignature": None}},
        {"title": "   "},
        {"config": {"defaultScopes": "   "}},
        {"config": {"clientId": "  saas-broker  "}},
        {"config": {"userInfoUrl": " https://kc.test/userinfo "}},
    ],
)
def test_identity_reset_and_trim_survive_apply_readback(patch):
    provider = NormalizingCatalog({"Tenants": [organization_with(IDP)]})
    result = patch_resource(provider, "Tenants", "qe-acme", {"spec": {"identityProvider": patch}})
    assert result["status"] == "saved" and result["version"] == 3
    saved = provider.items("Tenants")[0]
    assert saved["spec"]["domains"] == ["acme.test"]
    assert saved["spec"]["identityProvider"]["config"]["clientSecretSecretName"] == "qe-acme-broker"


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"config": {"userInfoUrl": 123}}, "userInfoUrl.*string"),
        ({"config": {"logoutUrl": []}}, "logoutUrl.*string"),
        ({"config": {"logoutUrl": "https://[invalid"}}, "HTTPS"),
        ({"title": 123}, "title.*string"),
        ({"description": False}, "description.*string"),
        ({"enabled": False}, "enabled must be true"),
        ({"config": {"validateSignature": "false"}}, "validateSignature.*boolean"),
        ({"config": None}, "config.*required"),
    ],
)
def test_invalid_identity_values_have_sanitized_errors(patch, message):
    with pytest.raises(AgError, match=message):
        plan_patch(
            Catalog({"Tenants": [organization_with(IDP)]}),
            "Tenants",
            "qe-acme",
            {"spec": {"identityProvider": patch}},
        )


@pytest.mark.parametrize("identity", [None, IDP])
def test_empty_identity_patch_is_refused(identity):
    with pytest.raises(AgError, match="nonempty identity provider patch"):
        plan_patch(
            Catalog({"Tenants": [organization_with(identity)]}),
            "Tenants",
            "qe-acme",
            {"spec": {"identityProvider": {}}},
        )


@pytest.mark.parametrize("patch", [{"config": {}}, {"title": "qe-acme"}])
def test_unchanged_identity_patch_is_refused(patch):
    with pytest.raises(AgError, match="nothing to change"):
        patch_resource(
            Catalog({"Tenants": [organization_with(IDP)]}),
            "Tenants",
            "qe-acme",
            {"spec": {"identityProvider": patch}},
        )


def test_added_identity_normalizes_empty_defaults_and_strings():
    added = copy.deepcopy(IDP)
    added.update(title="   ", enabled=None)
    added["config"].update(defaultScopes="   ", validateSignature=None, clientId=" saas-broker ")
    plan = plan_patch(
        Catalog({"Tenants": [organization_with()]}),
        "Tenants",
        "qe-acme",
        {"spec": {"identityProvider": added}},
    )
    assert plan.updated["spec"]["identityProvider"] == IDP


def test_jwks_url_is_required_only_while_signatures_are_validated():
    """Backend normalizeIdentityProvider (cd03b7f, PR #86): jwksUrl optional without
    signature validation, required otherwise (validateSignature defaults to true)."""
    without_jwks = copy.deepcopy(IDP)
    without_jwks["config"].pop("jwksUrl", None)
    with pytest.raises(AgError, match="requires jwksUrl"):
        plan_patch(
            Catalog({"Tenants": [organization_with()]}),
            "Tenants",
            "qe-acme",
            {"spec": {"identityProvider": without_jwks}},
        )
    without_jwks["config"]["validateSignature"] = False
    plan = plan_patch(
        Catalog({"Tenants": [organization_with()]}),
        "Tenants",
        "qe-acme",
        {"spec": {"identityProvider": without_jwks}},
    )
    assert "jwksUrl" not in plan.updated["spec"]["identityProvider"]["config"]
