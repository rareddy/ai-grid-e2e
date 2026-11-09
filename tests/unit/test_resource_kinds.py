"""Resource kind descriptors stay consistent with the parser and drive patch policy."""

import argparse
import copy

import pytest

from ai_grid_e2e.cli import parser
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.patching import prepare
from ai_grid_e2e.provider_resources import plan_patch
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
