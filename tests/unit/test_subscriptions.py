"""Offline CPA-GIT-11/RHAI-19921 prerequisites (P0/Auto/provider admin).

These contracts do not execute CPA-UI-12/RHAI-19922 (P0/Partial/OQ-9),
prove live GitOps convergence, or establish inference authorization.
"""

import copy
import json
import re
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from ai_grid_e2e.cli import main
from ai_grid_e2e.keycloak.groups import GroupOptions, apply_group
from ai_grid_e2e.keycloak.subscription_groups import discover_subscription_groups
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.provider import Provider
from ai_grid_e2e.subscriptions import (
    SUBSCRIPTION_MARKER,
    SubscriptionOptions,
    apply_subscription,
    organization_context,
    plan_subscription,
    remove_subscription,
)
from tests.support.fakes import BASE, SHARED, ProviderServer, onboard_organization

# The provider appends a generated suffix; the fake numbers its creates.
FINAL = "qe-standard-000001"

PROVIDER_URL = "https://provider.test"
ORG = "actual-generated-org-id"


@pytest.fixture
def catalog(users):
    server, kc = users
    onboard_organization(server)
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
    context = discover_subscription_groups(
        kc, organization_context(provider, "qe-example")["organization"]
    )
    assert context["realm"] == "qe-example"
    assert set(context["groups"]) == {"research", "engineering"}
    assert context["organization"]["id"] == ORG
    assert not server.writes


def test_organization_requires_exact_unambiguous_link(catalog):
    server, kc, backend, provider = catalog
    with pytest.raises(KeycloakError, match="No enabled organization"):
        organization_context(provider, "example")
    org = copy.deepcopy(server.data[SHARED + "/organizations"][0])
    org["id"] = "second-org"
    server.data[SHARED + "/organizations"].append(org)
    backend.extra_organizations.append({"id": "second-org", "metadata": {"name": "qe-example"}})
    with pytest.raises(KeycloakError, match="Multiple matches"):
        discover_subscription_groups(
            kc, organization_context(provider, "qe-example")["organization"]
        )


def test_remote_or_ambiguous_identity_providers_are_not_guessed(catalog):
    server, kc, _, cpa = catalog
    provider = next(
        p
        for p in server.data[SHARED + "/identity-provider/instances"]
        if p.get("config", {}).get("issuer") == BASE + "/realms/qe-example"
    )
    provider["config"]["issuer"] = "https://elsewhere.test/realms/qe-example"
    with pytest.raises(KeycloakError, match="linked local company realm"):
        discover_subscription_groups(kc, organization_context(cpa, "qe-example")["organization"])


def test_preview_has_no_mutations_and_uses_actual_organization(catalog):
    server, kc, backend, provider = catalog
    plan = plan_subscription(provider, options())
    summary = plan.summary()
    assert summary["organization_id"] == ORG
    assert summary["maas_groups"] == ["research"]
    assert summary["policy_groups"] == [ORG + "/research"]
    assert summary["desired"]["spec"]["modelRefs"] == [
        {"name": "opt-125m", "tokenRateLimits": [{"limit": "1000", "window": "1m"}]}
    ]
    assert not server.writes and not backend.writes
    assert all(procedure in ("Get", "List") for _, procedure, _ in backend.requests)


def test_create_reuse_and_remove_pair_with_version_lock(catalog):
    server, kc, backend, provider = catalog
    result = apply_subscription(provider, options())
    assert result["status"] == "saved"
    assert backend.subscriptions[FINAL]["metadata"]["annotations"][
        SUBSCRIPTION_MARKER.key
    ].startswith("ag-subscription:")
    assert backend.policies[FINAL + "-policy"]["subjectGroups"] == [ORG + "/research"]
    writes = list(backend.writes)
    assert apply_subscription(provider, options())["status"] == "unchanged"
    assert backend.writes == writes
    result = remove_subscription(provider, options())
    assert result["status"] == "catalog-entry-absent"
    assert backend.writes[-1] == ("Delete", {"id": FINAL, "resourceVersion": 1})
    assert not backend.subscriptions and not backend.policies
    assert remove_subscription(provider, options())["completed_actions"] == []
    assert not server.writes


@pytest.mark.parametrize("change", ["groups", "limits", "namespace", "guardrails"])
def test_existing_differences_are_not_overwritten(catalog, change):
    _, kc, backend, provider = catalog
    apply_subscription(provider, options())
    existing = backend.subscriptions[FINAL]
    if change == "groups":
        existing["spec"]["owner"]["groups"] = ["engineering"]
    elif change == "limits":
        existing["spec"]["modelRefs"][0]["tokenRateLimits"][0]["limit"] = "2000"
    elif change == "namespace":
        existing["spec"]["modelRefs"][0].pop("modelId")
        existing["spec"]["modelRefs"][0]["namespace"] = "foreign-namespace"
    else:
        existing["spec"]["modelRefs"][0]["guardrails"] = [{"refName": "other"}]
    backend.writes.clear()
    with pytest.raises(KeycloakError):
        apply_subscription(provider, options())
    assert not backend.writes


def test_same_requested_name_in_another_organization_creates_a_separate_subscription(catalog):
    _, kc, backend, provider = catalog
    apply_subscription(provider, options())
    backend.subscriptions[FINAL]["spec"]["organization"]["id"] = "another-company"
    result = apply_subscription(provider, options())
    assert result["subscription_id"] == "qe-standard-000002"
    assert backend.subscriptions[FINAL]["spec"]["organization"]["id"] == "another-company"


def test_create_uses_the_generated_id_and_reruns_find_it_by_requested_name(catalog):
    _, kc, backend, provider = catalog
    result = apply_subscription(provider, options())
    assert result["status"] == "saved" and result["subscription_id"] == FINAL
    created = backend.subscriptions[FINAL]
    assert created["metadata"]["annotations"]["openshift.io/display-name"] == "qe-standard"
    create = [payload for procedure, payload in backend.writes if procedure == "Create"][0]
    assert create["object"]["id"] == "qe-standard"
    assert re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
        create["requestToken"],
    )
    backend.writes.clear()
    again = apply_subscription(provider, options())
    assert again["status"] == "unchanged" and again["subscription_id"] == FINAL
    assert not backend.writes
    # Either the requested name or the final ID selects it for removal.
    plan = plan_subscription(provider, replace(options(), name=FINAL), removing=True)
    assert plan.state["existing"]["id"] == FINAL


def test_lost_create_answer_is_recovered_through_the_ownership_marker(catalog):
    _, kc, backend, provider = catalog
    backend.lose_create_answer = True
    result = apply_subscription(provider, options())
    assert result["subscription_id"] == FINAL
    assert [procedure for procedure, _ in backend.writes].count("Create") == 1


def test_earlier_ag_subscription_without_display_name_is_found_by_requested_name(catalog):
    _, kc, backend, provider = catalog
    apply_subscription(provider, options())
    del backend.subscriptions[FINAL]["metadata"]["annotations"]["openshift.io/display-name"]
    backend.writes.clear()
    assert apply_subscription(provider, options())["status"] == "unchanged"
    assert not backend.writes


def test_ambiguous_requested_name_asks_for_the_exact_id(catalog):
    _, kc, backend, provider = catalog
    apply_subscription(provider, options())
    copy_ = dict(backend.subscriptions[FINAL], id="qe-standard-zzzzzz")
    backend.subscriptions["qe-standard-zzzzzz"] = copy_
    with pytest.raises(KeycloakError, match="use the exact subscription ID"):
        plan_subscription(provider, options(), removing=True)


def test_requested_name_is_limited_to_the_provider_base_length(catalog):
    _, kc, backend, provider = catalog
    with pytest.raises(KeycloakError, match="at most 49 characters"):
        apply_subscription(provider, replace(options(), name="q" * 50))
    assert not backend.writes


def test_removal_never_crosses_organization_even_with_allow_unmanaged(catalog):
    _, kc, backend, provider = catalog
    apply_subscription(provider, options())
    backend.subscriptions[FINAL]["spec"]["organization"]["id"] = "other-company"
    backend.writes.clear()
    with pytest.raises(KeycloakError, match="another organization"):
        remove_subscription(provider, options(), allow_unmanaged=True)
    assert not backend.writes


def test_reused_subscription_is_not_claimed_and_needs_unmanaged_removal(catalog):
    _, kc, backend, provider = catalog
    apply_subscription(provider, options())
    del backend.subscriptions[FINAL]["metadata"]["annotations"][SUBSCRIPTION_MARKER.key]
    backend.writes.clear()
    assert apply_subscription(provider, options())["status"] == "unchanged"
    assert not backend.writes
    with pytest.raises(KeycloakError, match="ownership"):
        remove_subscription(provider, options())
    remove_subscription(provider, options(), allow_unmanaged=True)


def test_concurrent_edit_aborts_deletion_without_retry(catalog):
    _, kc, backend, provider = catalog
    apply_subscription(provider, options())
    backend.concurrent_edit = True
    backend.writes.clear()
    with pytest.raises(KeycloakError, match="HTTP 409"):
        remove_subscription(provider, options())
    assert len(backend.writes) == 1
    assert FINAL in backend.subscriptions


@pytest.mark.parametrize("drop", ["drop_owner", "drop_policy"])
def test_partial_creation_is_reported_without_automatic_rollback(catalog, drop):
    _, kc, backend, provider = catalog
    setattr(backend, drop, True)
    with pytest.raises(KeycloakError, match="catalog"):
        apply_subscription(provider, options())
    assert FINAL in backend.subscriptions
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
        plan_subscription(provider, options(**changes))
    assert not backend.requests
    assert not backend.writes


def test_model_definitions_must_exist_and_provider_must_match(catalog):
    _, kc, backend, provider = catalog
    with pytest.raises(KeycloakError, match="absent"):
        apply_subscription(provider, options(models=("undefined",)))
    backend.org_id = "other-org"
    with pytest.raises(KeycloakError, match="do not match"):
        apply_subscription(provider, options())
    assert not backend.writes


def test_unlimited_is_explicit_and_model_catalog_is_paginated(catalog):
    _, kc, backend, provider = catalog
    backend.models.extend({"id": f"model-{i}"} for i in range(105))
    result = apply_subscription(
        provider, options(models=("model-104",), unlimited=True, token_limit=None, window=None)
    )
    assert result["status"] == "saved"
    model = backend.subscriptions[FINAL]["spec"]["modelRefs"][0]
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
        "--groups-from-keycloak",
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
    monkeypatch.setattr("builtins.input", lambda prompt="": print(prompt, end="") or next(answers))
    assert (
        main(
            [
                "create",
                "subscription",
                "--groups-from-keycloak",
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


@pytest.mark.parametrize("version", [None, True, False, 0, -1, "1"])
def test_removal_requires_usable_version_even_when_unmanaged(catalog, version):
    _, kc, backend, provider = catalog
    apply_subscription(provider, options())
    backend.subscriptions[FINAL]["metadata"]["version"] = version
    backend.writes.clear()
    with pytest.raises(KeycloakError, match="unlocked deletion"):
        remove_subscription(provider, options(), allow_unmanaged=True)
    assert not backend.writes


def test_removal_does_not_require_company_realm_or_group_definitions(catalog):
    server, kc, _, provider = catalog
    apply_subscription(provider, options())
    server.data[SHARED + "/organizations/" + ORG + "/identity-providers"] = []
    assert remove_subscription(provider, options())["status"] == "catalog-entry-absent"


def test_organization_identity_is_not_read_from_keycloak(catalog, monkeypatch):
    _, kc, _, provider = catalog
    original = kc.all

    def read(path):
        assert not path.startswith(SHARED + "/organizations?")
        return original(path)

    monkeypatch.setattr(kc, "all", read)
    context = discover_subscription_groups(
        kc, organization_context(provider, "qe-example")["organization"]
    )
    assert context["organization"]["id"] == ORG
    assert set(context["groups"]) == {"research", "engineering"}


def test_subscription_removal_never_connects_to_keycloak(catalog, monkeypatch, tmp_path):
    install_cli_transport(catalog, monkeypatch, tmp_path)
    _, kc, backend, provider = catalog
    apply_subscription(provider, options())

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
    assert FINAL not in backend.subscriptions


def test_cli_interactive_no_groups_stops_before_model_and_quota_prompts(
    catalog, monkeypatch, tmp_path, capsys
):
    install_cli_transport(catalog, monkeypatch, tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter(["n", "n"])
    monkeypatch.setattr("builtins.input", lambda prompt="": print(prompt, end="") or next(answers))
    assert (
        main(
            [
                "create",
                "subscription",
                "qe-standard",
                "--organization",
                "qe-example",
                "--groups-from-keycloak",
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
    apply_subscription(provider, options())
    policy = backend.policies[FINAL + "-policy"]
    if change == "missing":
        del backend.policies[FINAL + "-policy"]
    elif change == "models":
        policy["modelRefs"] = []
    elif change == "groups":
        policy["subjectGroups"] = [ORG + "/engineering"]
    else:
        policy["subjectUsers"] = ["unrequested-user"]
    backend.writes.clear()
    with pytest.raises(KeycloakError, match="managed policy"):
        apply_subscription(provider, options())
    assert not backend.writes


def test_subscription_accepts_cpa_qualified_policy_and_reuses_without_writes(catalog):
    _, _, backend, provider = catalog
    selected = options()
    result = apply_subscription(provider, selected)
    assert result["status"] == "saved"
    assert result["maas_groups"] == ["research"]
    assert result["policy_groups"] == [ORG + "/research"]
    backend.writes.clear()
    assert apply_subscription(provider, selected)["status"] == "unchanged"
    assert not backend.writes


@pytest.mark.parametrize("change", ["bare-group", "foreign-org", "users", "model-namespace"])
def test_policy_verification_preserves_authorization_boundaries(catalog, change):
    _, _, backend, provider = catalog
    selected = options()
    apply_subscription(provider, selected)
    policy = backend.policies[FINAL + "-policy"]
    if change == "bare-group":
        policy["subjectGroups"] = ["research"]
    elif change == "foreign-org":
        policy["subjectGroups"] = ["another-org/research"]
    elif change == "users":
        policy["subjectUsers"] = ["unrequested-user"]
    else:
        policy["modelRefs"][0]["namespace"] = "another-namespace"
    backend.writes.clear()
    with pytest.raises(KeycloakError, match="managed policy"):
        apply_subscription(provider, selected)
    assert not backend.writes


def forbid_directory(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Manual subscription creation must not use Keycloak")

    monkeypatch.setattr("ai_grid_e2e.subscription_cli.keycloak_connection", forbidden)
    monkeypatch.setattr("ai_grid_e2e.subscription_cli.resolve_target", forbidden)


def manual_create():
    return [
        "create",
        "subscription",
        "qe-standard",
        "--organization",
        "qe-example",
        "--provider-url",
        PROVIDER_URL,
        "--model",
        "opt-125m",
        "--token-limit",
        "1000",
        "--window",
        "1m",
        "-o",
        "json",
    ]


def test_library_accepts_group_list_without_directory_definitions(catalog, monkeypatch):
    server, kc, backend, provider = catalog

    def forbidden(*args, **kwargs):
        raise AssertionError("Library must not read the directory")

    monkeypatch.setattr(kc, "api", forbidden)
    groups = ["external-research", "external-engineering"]
    selected = options(groups=groups)
    groups.append("unselected")
    result = apply_subscription(provider, selected)
    assert result["status"] == "saved"
    assert result["groups"] == ["external-research", "external-engineering"]
    assert backend.policies[FINAL + "-policy"]["subjectGroups"] == [
        ORG + "/" + group for group in sorted(selected.groups)
    ]
    assert not server.writes


@pytest.mark.parametrize("groups", ["research", [None], [1], {"research"}])
def test_library_rejects_malformed_group_lists(groups):
    with pytest.raises(KeycloakError, match="Groups must"):
        options(groups=groups)


def test_manual_cli_create_and_replay_require_only_cpa(catalog, monkeypatch, tmp_path, capsys):
    install_cli_transport(catalog, monkeypatch, tmp_path)
    forbid_directory(monkeypatch)
    monkeypatch.delenv("AI_GRID_DIRECTORY_READ_TOKEN")
    command = [*manual_create(), "--group", "external-users", "--group", "external-admins"]
    assert main([*command, "--apply"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "saved"
    assert "keycloak_url" not in result
    assert result["groups"] == ["external-users", "external-admins"]
    records = [
        json.loads(line)
        for file in Path(".logs").glob("*.log")
        for line in file.read_text().splitlines()
    ]
    execution = next(record for record in records if record["event"] == "execution")
    replay = execution["replay_argv"]
    assert replay.count("--group") == 2
    assert "external-users" in replay and "external-admins" in replay
    assert "--url" not in replay and "--token-env" not in replay
    assert "--groups-from-keycloak" not in replay
    assert main([*replay[1:], "-o", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "unchanged"


def test_manual_interactive_group_entry(catalog, monkeypatch, tmp_path, capsys):
    install_cli_transport(catalog, monkeypatch, tmp_path)
    forbid_directory(monkeypatch)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": print(prompt, end="") or "engineering, research engineering",
    )
    assert main([*manual_create(), "-i", "--dry-run"]) == 0
    captured = capsys.readouterr()
    assert "AI Grid Tenant User groups (comma-separated names)" in captured.err
    result = json.loads(captured.out)
    assert result["groups"] == ["engineering", "research"]
    assert not catalog[2].writes


def test_manual_unattended_missing_groups_never_prompts(catalog, monkeypatch, tmp_path, capsys):
    install_cli_transport(catalog, monkeypatch, tmp_path)
    forbid_directory(monkeypatch)

    def forbidden():
        raise AssertionError("Automated commands cannot prompt")

    monkeypatch.setattr("builtins.input", forbidden)
    assert main(manual_create()) == 1
    assert "group" in capsys.readouterr().err.lower()
    assert not catalog[2].writes


def test_manifest_groups_do_not_require_keycloak(catalog, monkeypatch, tmp_path, capsys):
    install_cli_transport(catalog, monkeypatch, tmp_path)
    forbid_directory(monkeypatch)
    resource = tmp_path / "subscription.json"
    resource.write_text(
        json.dumps(
            {
                "apiVersion": "ai-grid.io/v1alpha1",
                "kind": "Subscription",
                "metadata": {"name": "qe-standard", "organization": "qe-example"},
                "spec": {
                    "groups": ["external-users"],
                    "models": ["opt-125m"],
                    "tokenLimit": 1000,
                    "window": "1m",
                },
            }
        )
    )
    assert (
        main(
            ["create", "-f", str(resource), "--provider-url", PROVIDER_URL, "--apply", "-o", "json"]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["groups"] == ["external-users"]


def test_opt_in_rejects_unknown_group_without_writing(catalog, monkeypatch, tmp_path, capsys):
    install_cli_transport(catalog, monkeypatch, tmp_path)
    assert (
        main(
            [
                *manual_create(),
                "--url",
                BASE,
                "--groups-from-keycloak",
                "--group",
                "unknown",
                "--apply",
            ]
        )
        == 1
    )
    assert "Group definitions are missing" in capsys.readouterr().err
    assert not catalog[2].writes


def test_opt_in_discovery_failure_does_not_fall_back_to_manual(
    catalog, monkeypatch, tmp_path, capsys
):
    install_cli_transport(catalog, monkeypatch, tmp_path)
    catalog[0].data[SHARED + "/organizations/" + ORG + "/identity-providers"] = []
    assert (
        main(
            [
                *manual_create(),
                "--url",
                BASE,
                "--groups-from-keycloak",
                "--group",
                "research",
                "--apply",
            ]
        )
        == 1
    )
    assert "linked local company realm" in capsys.readouterr().err
    assert not catalog[2].writes


@pytest.mark.parametrize("realm", [{"realm": "qe.example"}, {"shared_realm": "saas.x"}])
def test_group_discovery_names_a_mistyped_realm(catalog, realm):
    server, kc, _, provider = catalog
    organization = organization_context(provider, "qe-example")["organization"]
    name = next(iter(realm.values()))
    with pytest.raises(KeycloakError, match=f"Keycloak realm '{name}' was not found"):
        if "realm" in realm:
            discover_subscription_groups(kc, organization, realm=name)
        else:
            discover_subscription_groups(kc, organization, name)
    assert not server.writes


def test_group_discovery_does_not_require_shared_realm_root(catalog, monkeypatch):
    server, kc, _, provider = catalog
    original = kc.api
    reads = []

    def limited_reader(path, *args, **kwargs):
        reads.append(path)
        assert path != SHARED, "Limited reader cannot GET the shared realm root"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(kc, "api", limited_reader)
    organization = organization_context(provider, "qe-example")["organization"]
    result = discover_subscription_groups(kc, organization, realm="qe-example")
    assert result["realm"] == "qe-example"
    assert reads.count("/admin/realms/qe-example") == 1
    assert not server.writes
