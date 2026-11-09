"""Offline CPA-GIT-11/RHAI-19921 prerequisites (P0/Auto/provider admin).

These contracts do not execute CPA-UI-12/RHAI-19922 (P0/Partial/OQ-9),
prove live GitOps convergence, or establish inference authorization.
"""

import copy
import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e.cli import main
from ai_grid_e2e.keycloak.groups import GroupOptions, apply_group
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.provider import Provider
from ai_grid_e2e.subscriptions import (
    SUBSCRIPTION_OWNER,
    SubscriptionOptions,
    apply_subscription,
    organization_context,
    plan_subscription,
    remove_subscription,
)
from tests.support.fakes import BASE, SHARED, ProviderServer

PROVIDER_URL = "https://provider.test"
ORG = "actual-generated-org-id"


@pytest.fixture
def catalog(users):
    server, kc = users
    apply_group(kc, GroupOptions("qe-example", "research"))
    apply_group(kc, GroupOptions("qe-example", "engineering"))
    server.writes.clear()
    provider_server = ProviderServer()
    with httpx.Client(
        base_url=PROVIDER_URL + "/", transport=httpx.MockTransport(provider_server.handle)
    ) as http:
        yield server, kc, provider_server, Provider(http, "private-provider-token")


def options(**kwargs):
    return replace(
        SubscriptionOptions(
            "qe-standard",
            "qe-example",
            groups=("research",),
            models=("opt-125m",),
            token_limit=1000,
            window="1m",
        ),
        **kwargs,
    )


def test_organization_name_resolves_company_realm_and_unassigned_groups(catalog):
    server, kc, _, provider = catalog
    context = organization_context(kc, "qe-example", "saas", provider=provider)
    assert context["realm"] == "qe-example"
    assert set(context["groups"]) == {"research", "engineering"}
    assert context["organization"]["id"] == ORG
    assert not server.writes


def test_organization_requires_exact_unambiguous_link(catalog):
    server, kc, backend, provider = catalog
    with pytest.raises(KeycloakError, match="No enabled organization"):
        organization_context(kc, "example", "saas", provider=provider)
    org = copy.deepcopy(server.data[SHARED + "/organizations"][0])
    org["id"] = "second-org"
    server.data[SHARED + "/organizations"].append(org)
    backend.extra_organizations.append({"id": "second-org", "metadata": {"name": "qe-example"}})
    with pytest.raises(KeycloakError, match="Multiple matches"):
        organization_context(kc, "qe-example", "saas", provider=provider)


def test_remote_or_ambiguous_identity_providers_are_not_guessed(catalog):
    server, kc, _, cpa = catalog
    provider = next(
        p
        for p in server.data[SHARED + "/identity-provider/instances"]
        if p.get("config", {}).get("issuer") == BASE + "/realms/qe-example"
    )
    provider["config"]["issuer"] = "https://elsewhere.test/realms/qe-example"
    with pytest.raises(KeycloakError, match="linked local company realm"):
        organization_context(kc, "qe-example", "saas", provider=cpa)


def test_preview_has_no_mutations_and_uses_actual_organization(catalog):
    server, kc, backend, provider = catalog
    plan = plan_subscription(kc, provider, options())
    summary = plan.summary()
    assert summary["organization_id"] == ORG
    assert summary["maas_groups"] == [ORG + "/research"]
    assert summary["desired"]["spec"]["modelRefs"] == [
        {"name": "opt-125m", "tokenRateLimits": [{"limit": "1000", "window": "1m"}]}
    ]
    assert not server.writes and not backend.writes
    assert all(procedure in ("Get", "List") for _, procedure, _ in backend.requests)


def test_create_reuse_and_remove_pair_with_version_lock(catalog):
    server, kc, backend, provider = catalog
    result = apply_subscription(kc, provider, options())
    assert result["status"] == "saved"
    assert backend.subscriptions["qe-standard"]["metadata"]["annotations"][
        SUBSCRIPTION_OWNER
    ].startswith("ag-subscription:")
    assert backend.policies["qe-standard-policy"]["subjectGroups"] == [ORG + "/research"]
    writes = list(backend.writes)
    assert apply_subscription(kc, provider, options())["status"] == "unchanged"
    assert backend.writes == writes
    result = remove_subscription(kc, provider, options())
    assert result["status"] == "catalog-entry-absent"
    assert backend.writes[-1] == ("Delete", {"id": "qe-standard", "resourceVersion": 1})
    assert not backend.subscriptions and not backend.policies
    assert remove_subscription(kc, provider, options())["completed_actions"] == []
    assert not server.writes


@pytest.mark.parametrize("change", ["groups", "limits", "organization", "namespace", "guardrails"])
def test_existing_differences_are_not_overwritten(catalog, change):
    _, kc, backend, provider = catalog
    apply_subscription(kc, provider, options())
    existing = backend.subscriptions["qe-standard"]
    if change == "groups":
        existing["spec"]["owner"]["groups"] = ["engineering"]
    elif change == "limits":
        existing["spec"]["modelRefs"][0]["tokenRateLimits"][0]["limit"] = "2000"
    elif change == "organization":
        existing["spec"]["organization"]["id"] = "another-company"
    elif change == "namespace":
        existing["spec"]["modelRefs"][0].pop("modelId")
        existing["spec"]["modelRefs"][0]["namespace"] = "foreign-namespace"
    else:
        existing["spec"]["modelRefs"][0]["guardrails"] = [{"refName": "other"}]
    backend.writes.clear()
    with pytest.raises(KeycloakError):
        apply_subscription(kc, provider, options())
    assert not backend.writes


def test_removal_never_crosses_organization_even_with_allow_unmanaged(catalog):
    _, kc, backend, provider = catalog
    apply_subscription(kc, provider, options())
    backend.subscriptions["qe-standard"]["spec"]["organization"]["id"] = "other-company"
    backend.writes.clear()
    with pytest.raises(KeycloakError, match="another organization"):
        remove_subscription(kc, provider, options(), allow_unmanaged=True)
    assert not backend.writes


def test_reused_subscription_is_not_claimed_and_needs_unmanaged_removal(catalog):
    _, kc, backend, provider = catalog
    apply_subscription(kc, provider, options())
    del backend.subscriptions["qe-standard"]["metadata"]["annotations"][SUBSCRIPTION_OWNER]
    backend.writes.clear()
    assert apply_subscription(kc, provider, options())["status"] == "unchanged"
    assert not backend.writes
    with pytest.raises(KeycloakError, match="ownership"):
        remove_subscription(kc, provider, options())
    remove_subscription(kc, provider, options(), allow_unmanaged=True)


def test_concurrent_edit_aborts_deletion_without_retry(catalog):
    _, kc, backend, provider = catalog
    apply_subscription(kc, provider, options())
    backend.concurrent_edit = True
    backend.writes.clear()
    with pytest.raises(KeycloakError, match="HTTP 409"):
        remove_subscription(kc, provider, options())
    assert len(backend.writes) == 1
    assert "qe-standard" in backend.subscriptions


@pytest.mark.parametrize("drop", ["drop_owner", "drop_policy"])
def test_partial_creation_is_reported_without_automatic_rollback(catalog, drop):
    _, kc, backend, provider = catalog
    setattr(backend, drop, True)
    with pytest.raises(KeycloakError, match="catalog"):
        apply_subscription(kc, provider, options())
    assert "qe-standard" in backend.subscriptions
    assert [procedure for procedure, _ in backend.writes] == ["Create"]


@pytest.mark.parametrize(
    "changes",
    [
        {"token_limit": 0},
        {"token_limit": 1000000001},
        {"window": "1d"},
        {"window": "8785h"},
        {"window": "0m"},
        {"unlimited": True},
        {"models": ()},
        {"groups": ()},
        {"groups": ("engineering/inference",)},
        {"name": "invalid_name"},
    ],
)
def test_invalid_input_stops_before_network_or_writes(catalog, changes):
    _, kc, backend, provider = catalog
    with pytest.raises(KeycloakError):
        plan_subscription(kc, provider, options(**changes))
    assert not backend.requests
    assert not backend.writes


def test_group_and_model_definitions_must_exist_and_provider_must_match(catalog):
    _, kc, backend, provider = catalog
    with pytest.raises(KeycloakError, match="Group definitions"):
        apply_subscription(kc, provider, options(groups=("undefined",)))
    with pytest.raises(KeycloakError, match="absent"):
        apply_subscription(kc, provider, options(models=("undefined",)))
    backend.org_id = "other-org"
    with pytest.raises(KeycloakError, match="do not match"):
        apply_subscription(kc, provider, options())
    assert not backend.writes


def test_unlimited_is_explicit_and_model_catalog_is_paginated(catalog):
    _, kc, backend, provider = catalog
    backend.models.extend({"id": f"model-{i}"} for i in range(105))
    result = apply_subscription(
        kc, provider, options(models=("model-104",), unlimited=True, token_limit=None, window=None)
    )
    assert result["status"] == "saved"
    model = backend.subscriptions["qe-standard"]["spec"]["modelRefs"][0]
    assert model["unlimited"] is True
    assert "tokenRateLimits" not in model


def install_cli_transport(catalog, monkeypatch, tmp_path):
    server, _, backend, _ = catalog
    server.read_token = "secret-directory-read-token"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_DIRECTORY_READ_TOKEN", "secret-directory-read-token")
    monkeypatch.setenv("AI_GRID_PROVIDER_TOKEN", "private-provider-token")
    client_class = httpx.Client

    def client(**kwargs):
        handler = backend.handle if kwargs["base_url"].startswith(PROVIDER_URL) else server.handle
        return client_class(**kwargs, transport=httpx.MockTransport(handler))

    monkeypatch.setattr("ai_grid_e2e.connections.httpx.Client", client)


def test_cli_preview_apply_confirmation_and_sanitized_replay(
    catalog, monkeypatch, tmp_path, capsys
):
    install_cli_transport(catalog, monkeypatch, tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    _, _, backend, _ = catalog
    common = [
        "--organization",
        "qe-example",
        "--url",
        BASE,
        "--provider-url",
        PROVIDER_URL,
        "-o",
        "json",
    ]
    create = [
        "create",
        "subscription",
        "qe-standard",
        *common,
        "--group",
        "research",
        "--model",
        "opt-125m",
        "--token-limit",
        "1000",
        "--window",
        "1m",
    ]
    assert main(create) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "preview"
    assert not backend.writes
    assert main([*create, "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "saved"
    writes = list(backend.writes)
    remove = ["remove", "subscription", "qe-standard", *common, "--apply"]
    assert main(remove) == 1
    assert "confirmation" in capsys.readouterr().err
    assert backend.writes == writes
    assert main([*remove, "--confirm-subscription", "wrong/qe-standard"]) == 1
    capsys.readouterr()
    assert backend.writes == writes
    assert main([*remove, "--confirm-subscription", "qe-example/qe-standard"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "catalog-entry-absent"
    records = [
        json.loads(line)
        for file in Path(".logs").glob("*.log")
        for line in file.read_text().splitlines()
    ]
    execution = [record for record in records if record["event"] == "execution"][-1]
    assert "--confirm-subscription" not in execution["replay_argv"]
    assert ORG in execution["replay_argv"]
    assert "private-provider-token" not in json.dumps(records)
    assert "secret-admin-token" not in json.dumps(records)


def test_interactive_starts_with_organization_and_collects_groups_and_model_limits(
    catalog, monkeypatch, tmp_path, capsys
):
    install_cli_transport(catalog, monkeypatch, tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter(["qe-example", "qe-standard", "n", "y", "n", "y", "1000", "1m"])
    monkeypatch.setattr("builtins.input", lambda: next(answers))
    assert (
        main(
            [
                "create",
                "subscription",
                "--url",
                BASE,
                "--provider-url",
                PROVIDER_URL,
                "-i",
                "--dry-run",
                "-o",
                "json",
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert captured.err.startswith("Organization name or alias: ")
    result = json.loads(captured.out)
    assert result["groups"] == ["research"]
    assert result["desired"]["spec"]["modelRefs"] == [
        {"name": "opt-125m", "tokenRateLimits": [{"limit": "1000", "window": "1m"}]}
    ]
    assert not catalog[2].writes


@pytest.mark.parametrize(
    "status,body",
    [(401, {"secret": "private-details"}), (500, {"message": "private-details"}), (200, [])],
)
def test_provider_transport_suppresses_error_bodies(status, body):
    with httpx.Client(
        base_url=PROVIDER_URL,
        transport=httpx.MockTransport(lambda _: httpx.Response(status, json=body)),
    ) as http:
        with pytest.raises(KeycloakError) as caught:
            Provider(http, "token").call("Subscriptions", "Get", {"id": "qe-standard"})
    assert "private-details" not in str(caught.value)


def test_html_404_is_not_mistaken_for_missing_subscription():
    with httpx.Client(
        base_url=PROVIDER_URL,
        transport=httpx.MockTransport(lambda _: httpx.Response(404, text="private-details")),
    ) as http:
        with pytest.raises(KeycloakError) as failure:
            Provider(http, "token").call(
                "Subscriptions", "Get", {"id": "qe-standard"}, optional=True
            )
        assert failure.value.status_code == 404


def test_removal_requires_usable_version_even_when_unmanaged(catalog):
    _, kc, backend, provider = catalog
    apply_subscription(kc, provider, options())
    backend.subscriptions["qe-standard"]["metadata"].pop("version")
    backend.writes.clear()
    with pytest.raises(KeycloakError, match="unlocked deletion"):
        remove_subscription(kc, provider, options(), allow_unmanaged=True)
    assert not backend.writes


def test_removal_does_not_require_company_realm_or_group_definitions(catalog):
    server, kc, _, provider = catalog
    apply_subscription(kc, provider, options())
    server.data[SHARED + "/organizations/" + ORG + "/identity-providers"] = []
    assert remove_subscription(kc, provider, options())["status"] == "catalog-entry-absent"


def test_organization_identity_is_not_read_from_keycloak(catalog, monkeypatch):
    _, kc, _, provider = catalog
    original = kc.all

    def read(path):
        assert not path.startswith(SHARED + "/organizations?")
        return original(path)

    monkeypatch.setattr(kc, "all", read)
    context = organization_context(kc, "qe-example", "saas", provider=provider)
    assert context["organization"]["id"] == ORG
    assert set(context["groups"]) == {"research", "engineering"}


def test_subscription_removal_never_connects_to_keycloak(catalog, monkeypatch, tmp_path):
    install_cli_transport(catalog, monkeypatch, tmp_path)
    _, kc, backend, provider = catalog
    apply_subscription(kc, provider, options())

    def forbidden(*args, **kwargs):
        raise AssertionError("CPA subscription removal does not need Keycloak")

    monkeypatch.setattr("ai_grid_e2e.subscription_cli.keycloak_connection", forbidden)
    monkeypatch.setattr("ai_grid_e2e.subscription_cli.resolve_target", forbidden)
    assert (
        main(
            [
                "remove",
                "subscription",
                "qe-standard",
                "--organization",
                "qe-example",
                "--provider-url",
                PROVIDER_URL,
                "--apply",
                "--confirm-subscription",
                "qe-example/qe-standard",
            ]
        )
        == 0
    )
    assert "qe-standard" not in backend.subscriptions


def test_cli_interactive_no_groups_stops_before_model_and_quota_prompts(
    catalog, monkeypatch, tmp_path, capsys
):
    install_cli_transport(catalog, monkeypatch, tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter(["n", "n"])
    monkeypatch.setattr("builtins.input", lambda: next(answers))
    assert (
        main(
            [
                "create",
                "subscription",
                "qe-standard",
                "--organization",
                "qe-example",
                "--url",
                BASE,
                "--provider-url",
                PROVIDER_URL,
                "-i",
                "--dry-run",
            ]
        )
        == 1
    )
    assert "No groups selected" in capsys.readouterr().err
    assert not catalog[2].writes


@pytest.mark.parametrize("change", ["missing", "models", "groups", "users"])
def test_reuse_does_not_report_success_with_a_missing_or_mismatched_policy(catalog, change):
    _, kc, backend, provider = catalog
    apply_subscription(kc, provider, options())
    policy = backend.policies["qe-standard-policy"]
    if change == "missing":
        del backend.policies["qe-standard-policy"]
    elif change == "models":
        policy["modelRefs"] = []
    elif change == "groups":
        policy["subjectGroups"] = [ORG + "/engineering"]
    else:
        policy["subjectUsers"] = ["unrequested-user"]
    backend.writes.clear()
    with pytest.raises(KeycloakError, match="managed policy"):
        apply_subscription(kc, provider, options())
    assert not backend.writes
