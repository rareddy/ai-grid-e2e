"""CPA-GIT-13/RHAI-19925 support contracts (P0/Partial), not live acceptance.

Organization commands must never call Keycloak directly. CPA-UI-11/OQ-10
still requires real browser and reconciliation validation.
"""

import copy
import json

import httpx
import pytest

from ai_grid_e2e import connections
from ai_grid_e2e.cli import main

URL = "https://provider.test"
ID = "a0a00000-0000-4000-8000-000000000001"


@pytest.fixture
def cpa(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_PROVIDER_TOKEN", "private-provider-token")
    state = {
        "orgs": {},
        "calls": [],
        "writes": [],
        "subscriptions": [],
        "conflict": False,
        "drop": False,
        "create_status": 200,
    }

    def handle(request):
        assert request.url.host == "provider.test"
        assert request.headers["Authorization"] == "Bearer private-provider-token"
        service, method = request.url.path.removeprefix("/ai_grid.v1.").split("/")
        body = json.loads(request.content)
        state["calls"].append((service, method, copy.deepcopy(body)))
        if service == "Subscriptions" and method == "List":
            return httpx.Response(200, json={"items": state["subscriptions"]})
        assert service == "Tenants"
        if method == "List":
            return httpx.Response(200, json={"items": list(state["orgs"].values())})
        if method == "Get":
            obj = state["orgs"].get(body["id"])
            return (
                httpx.Response(200, json={"object": obj})
                if obj
                else httpx.Response(404, json={"code": "not_found"})
            )
        state["writes"].append((method, copy.deepcopy(body)))
        if method == "Create":
            if state["create_status"] != 200:
                return httpx.Response(
                    state["create_status"],
                    json={"code": "not_found", "message": "private-response"},
                )
            obj = copy.deepcopy(body["object"])
            obj["id"] = ID
            obj["metadata"]["version"] = 1
            state["orgs"][ID] = obj
            if state["drop"]:
                obj["spec"] = {}
            return httpx.Response(200, json={"object": obj})
        assert method == "Delete" and body["version"] == 1 and body["id"] == ID
        if state["conflict"]:
            return httpx.Response(409, json={"code": "aborted"})
        del state["orgs"][body["id"]]
        return httpx.Response(200, json={})

    client = httpx.Client
    monkeypatch.setattr(
        connections.httpx,
        "Client",
        lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs),
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("Organization lifecycle must use CPA exclusively")

    monkeypatch.setattr("ai_grid_e2e.cli.keycloak_connection", forbidden)
    monkeypatch.setattr("ai_grid_e2e.cli.resolve_target", forbidden)
    monkeypatch.setattr("ai_grid_e2e.tenant_auth.user_connection", forbidden)
    return state


def invoke(verb, name="qe-acme", *flags):
    # CPA requires at least one domain on create; tests that check its absence pass "--".
    if verb == "create" and "--domain" not in flags:
        flags = (
            (*flags, "--domain", "acme.test")
            if "--" not in flags
            else tuple(flag for flag in flags if flag != "--")
        )
    return main([verb, "organization", name, "--provider-url", URL, "-o", "json", *flags])


def test_cpa_create_preview_reuse_and_confirmed_versioned_removal(cpa, capsys):
    assert invoke("create") == 0 and not cpa["writes"]
    assert json.loads(capsys.readouterr().out)["status"] == "preview"
    assert invoke("create", "qe-acme", "--apply") == 0
    assert json.loads(capsys.readouterr().out)["organization_id"] == ID
    assert invoke("create", "qe-acme", "--apply") == 0
    assert json.loads(capsys.readouterr().out)["status"] == "unchanged"
    assert invoke("remove", "qe-acme", "--apply") == 1
    assert "confirmation" in capsys.readouterr().err
    assert invoke("remove", "qe-acme", "--apply", "--confirm-organization", "wrong") == 1
    capsys.readouterr()
    assert invoke("remove", "qe-acme", "--apply", "--confirm-organization", ID) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "removed"
    assert [method for method, _ in cpa["writes"]] == ["Create", "Delete"]


@pytest.mark.parametrize("allow_unmanaged", [False, True])
def test_removal_by_name_honors_protected_resolved_uuid(cpa, allow_unmanaged):
    from ai_grid_e2e.errors import AgError
    from ai_grid_e2e.organizations import (
        OrganizationOptions,
        organization_receipts,
        plan_organization,
    )
    from ai_grid_e2e.policy import protection_scope
    from ai_grid_e2e.provider_access import ProviderOverrides, open_provider

    assert invoke("create", "acme-corp", "--apply") == 0
    with open_provider(None, ProviderOverrides(url=URL)) as provider:
        from pathlib import Path

        inventory = organization_receipts(Path(".state/organizations"), provider.base)
        with protection_scope({"organizations": (ID,)}), pytest.raises(AgError, match="protected"):
            plan_organization(
                provider,
                inventory,
                OrganizationOptions("acme-corp"),
                removing=True,
                allow_unmanaged=allow_unmanaged,
            )
    assert [method for method, _ in cpa["writes"]] == ["Create"]


def test_direct_python_organization_lifecycle_uses_same_receipts_and_guards(cpa, tmp_path):
    from ai_grid_e2e.organizations import (
        OrganizationOptions,
        apply_organization,
        organization_receipts,
        plan_organization,
    )
    from ai_grid_e2e.provider_access import ProviderOverrides, open_provider

    with open_provider(None, ProviderOverrides(url=URL)) as provider:
        inventory = organization_receipts(tmp_path / "owned", provider.base)
        options = OrganizationOptions("qe-library", ("company.test",))
        assert plan_organization(provider, inventory, options).summary["status"] == "preview"
        assert not cpa["writes"]
        result = apply_organization(provider, inventory, options)
        assert result["status"] == "saved" and result["organization_id"] == ID
        result = apply_organization(provider, inventory, options, removing=True, expected_version=1)
        assert result["status"] == "removed"
        assert [method for method, _ in cpa["writes"]] == ["Create", "Delete"]
        assert all(method != "ListMembers" for _, method, _ in cpa["calls"])


def test_oidc_is_configured_by_cpa_with_only_a_secret_reference(cpa, capsys):
    flags = [
        "--realm",
        "qe-company",
        "--keycloak-url",
        "https://sso.test",
        "--client-secret-name",
        "qe-broker-secret",
        "--domain",
        "company.test",
    ]
    assert invoke("create", "qe-acme", *flags, "--apply") == 0
    obj = cpa["writes"][0][1]["object"]
    config = obj["spec"]["identityProvider"]["config"]
    assert config["issuer"] == "https://sso.test/realms/qe-company"
    assert config["clientSecretSecretName"] == "qe-broker-secret"
    assert config["jwksUrl"] == "https://sso.test/realms/qe-company/protocol/openid-connect/certs"
    assert obj["spec"]["domains"] == ["company.test"]
    assert "clientSecret" not in config


def test_idp_create_404_explains_prerequisites_without_retry_or_response_leak(cpa, capsys):
    cpa["create_status"] = 404
    assert (
        invoke(
            "create",
            "acme-corp",
            "--realm",
            "acme-corp",
            "--keycloak-url",
            "https://sso.test",
            "--client-secret-name",
            "acme-corp-broker",
            "--apply",
        )
        == 1
    )
    error = capsys.readouterr().err
    assert "HTTP 404" in error
    assert "AI_GRID_IDP_SECRET_NAMESPACE" in error and "client-secret" in error
    assert "not retried" in error and "private-response" not in error
    assert [method for method, _ in cpa["writes"]] == ["Create"]
    assert not cpa["orgs"]


@pytest.mark.parametrize(("status", "idp"), [(404, False), (403, True)])
def test_other_create_errors_keep_the_original_status_without_idp_hint(cpa, capsys, status, idp):
    cpa["create_status"] = status
    flags = (
        [
            "--realm",
            "acme-corp",
            "--keycloak-url",
            "https://sso.test",
            "--client-secret-name",
            "acme-corp-broker",
        ]
        if idp
        else []
    )
    assert invoke("create", "acme-corp", *flags, "--apply") == 1
    error = capsys.readouterr().err
    assert f"HTTP {status}" in error and "AI_GRID_IDP_SECRET_NAMESPACE" not in error
    assert "private-response" not in error
    assert [method for method, _ in cpa["writes"]] == ["Create"]


def test_interactive_realm_inputs_are_preserved_for_unattended_replay(
    cpa,
    monkeypatch,
    tmp_path,
    capsys,
):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter(
        ["qe-company", "acme.test, corp.acme.test", "https://sso.test", "qe-client-secret"]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert invoke("create", "qe-acme", "--", "-i", "--dry-run") == 0
    assert not cpa["writes"]
    records = [
        json.loads(line)
        for p in (tmp_path / ".logs").glob("*.log")
        for line in p.read_text().splitlines()
    ]
    replay = [r for r in records if r["event"] == "execution"][-1]["replay_argv"]
    assert "--keycloak-url" in replay and "https://sso.test" in replay
    assert "qe-client-secret" in replay and "--interactive" not in replay
    assert replay[replay.index("--domain") + 1] == "acme.test"
    assert replay.count("--domain") == 2 and "corp.acme.test" in replay


def test_interactive_domain_prompt_is_skipped_when_flags_supply_domains(cpa, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    prompts: list[str] = []
    answers = iter([""])

    def answer(label: str) -> str:
        prompts.append(label)
        return next(answers)

    monkeypatch.setattr("builtins.input", answer)
    assert invoke("create", "qe-acme", "-i", "--domain", "acme.test", "--dry-run") == 0
    assert not any("domain" in label.lower() for label in prompts)
    assert not cpa["writes"]


def test_removal_refuses_existing_subscriptions(cpa, capsys):
    assert invoke("create", "qe-acme", "--apply") == 0
    capsys.readouterr()
    cpa["subscriptions"] = [{"id": "sub", "spec": {"organization": {"id": ID}}}]
    assert invoke("remove", "qe-acme", "--apply", "--confirm-organization", ID) == 1
    assert "has subscriptions" in capsys.readouterr().err
    assert ID in cpa["orgs"]
    assert all(method != "Delete" for method, _ in cpa["writes"])


def test_removal_uses_only_cpa_organization_and_subscription_operations(cpa):
    # Company users/groups remain in the independent IdP. The fixture rejects
    # directory connections and any endpoint outside CPA's supported lifecycle.
    assert invoke("create", "acme-corp", "--apply") == 0
    cpa["calls"].clear()
    assert invoke("remove", "acme-corp", "--apply", "--confirm-organization", ID) == 0
    assert ID not in cpa["orgs"]
    assert {(service, method) for service, method, _ in cpa["calls"]} == {
        ("Tenants", "List"),
        ("Tenants", "Get"),
        ("Tenants", "Delete"),
        ("Subscriptions", "List"),
    }


def test_unmanaged_organization_requires_explicit_exception(cpa, tmp_path, capsys):
    cpa["orgs"][ID] = {"id": ID, "metadata": {"name": "qe-acme", "version": 1}, "spec": {}}
    assert invoke("remove") == 1
    err = capsys.readouterr().err
    assert f"Organization qe-acme ({ID}) was not created by this utility" in err
    assert "no creation receipt under " in err and "for CPA https://" in err
    assert "add --allow-unmanaged" in err
    assert (
        invoke("remove", "qe-acme", "--allow-unmanaged", "--apply", "--confirm-organization", ID)
        == 0
    )


def test_delete_conflict_fails_without_retry(cpa, capsys):
    assert invoke("create", "qe-acme", "--apply") == 0
    capsys.readouterr()
    cpa["conflict"] = True
    assert invoke("remove", "qe-acme", "--apply", "--confirm-organization", ID) == 1
    assert "HTTP 409" in capsys.readouterr().err
    assert len([method for method, _ in cpa["writes"] if method == "Delete"]) == 1


def test_dry_run_is_read_only_and_missing_org_is_not_found(cpa, capsys):
    assert invoke("create", "qe-acme", "--dry-run") == 0
    assert not cpa["writes"]
    capsys.readouterr()
    assert invoke("remove", "qe-missing", "--apply") == 1
    captured = capsys.readouterr()
    assert captured.out == "" and 'organization "qe-missing" not found' in captured.err
    assert invoke("remove", "qe-missing", "--apply", "--ignore-not-found") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["result"] == "not-found" and result["changed"] is False
    assert not cpa["writes"]


@pytest.mark.parametrize("name", ["saas", "main", "master", "grid-tenant-1", "grid-tenant-2"])
def test_system_and_seeded_organizations_stay_protected(cpa, name):
    assert invoke("create", name, "--apply") == 1
    assert not cpa["writes"]


def test_invalid_idp_secret_value_is_not_sent_or_audited(cpa, tmp_path):
    file = tmp_path / "idp.json"
    file.write_text(json.dumps({"config": {"clientSecret": "private-secret-value"}}))
    assert invoke("create", "qe-acme", "--idp-config-file", str(file), "--apply") == 1
    assert not cpa["calls"]
    assert "private-secret-value" not in "".join(
        p.read_text() for p in (tmp_path / ".logs").glob("*.log")
    )


@pytest.mark.parametrize("secret", ["ai-grid-idp-secrets/qe-acme-broker", "QE_Broker"])
def test_invalid_secret_name_is_refused_before_any_provider_call(cpa, capsys, secret):
    flags = ["--issuer", "https://sso.test/realms/qe-acme", "--client-secret-name", secret]
    assert invoke("create", "qe-acme", *flags, "--dry-run") == 1
    error = capsys.readouterr().err
    assert "must be a Kubernetes Secret name" in error
    assert ("without a namespace prefix" in error) == ("/" in secret)
    assert not cpa["calls"]


def test_create_readback_failure_retains_the_owned_uuid(cpa, tmp_path, capsys):
    cpa["drop"] = True
    assert invoke("create", "qe-acme", "--domain", "company.test", "--apply") == 1
    assert "differ" in capsys.readouterr().err
    receipts = list((tmp_path / ".state/organizations").glob("*.json"))
    assert len(receipts) == 1 and ID in json.loads(receipts[0].read_text())


def test_replay_omits_deletion_confirmation_and_never_has_keycloak_admin_options(cpa, tmp_path):
    assert invoke("create", "qe-acme", "--apply") == 0
    assert invoke("remove", "qe-acme", "--apply", "--confirm-organization", ID) == 0
    records = [
        json.loads(line)
        for p in (tmp_path / ".logs").glob("*.log")
        for line in p.read_text().splitlines()
    ]
    command = [r for r in records if r["event"] == "execution"][-1]["replay_argv"]
    assert ID in command and "--confirm-organization" not in command
    assert "--token-env" not in command and "--url" not in command
    assert "private-provider-token" not in json.dumps(records)


def test_organization_deletion_audits_missing_wrong_and_accepted_consent(cpa, tmp_path, capsys):
    assert invoke("create", "acme-corp", "--apply") == 0
    for confirmation in (None, "wrong", ID):
        flags = ("--confirm-organization", confirmation) if confirmation else ()
        assert invoke("remove", "acme-corp", "--apply", *flags) == (0 if confirmation == ID else 1)
    events = [
        json.loads(line)
        for path in (tmp_path / ".logs").glob("*.log")
        for line in path.read_text().splitlines()
    ]
    confirmations = [item for item in events if item["event"] == "deletion_confirmation"]
    assert [item["accepted"] for item in confirmations] == [False, False, True]
    assert all(
        item["resource"] == "organization" and item["target"] == ID for item in confirmations
    )
    execution = [item for item in events if item["event"] == "execution"][-1]
    assert "--confirm-organization" not in execution["replay_argv"]
    assert [method for method, _ in cpa["writes"]] == ["Create", "Delete"]


def test_create_without_a_domain_is_refused_before_any_provider_call(cpa, capsys):
    assert invoke("create", "qe-acme", "--", "--dry-run") == 1
    assert "at least one --domain" in capsys.readouterr().err
    assert not cpa["calls"]


def test_interactive_create_requires_a_domain(cpa, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter(["", " "])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert invoke("create", "qe-acme", "--", "-i", "--dry-run") == 1
    assert "at least one --domain" in capsys.readouterr().err
    assert not cpa["writes"]
