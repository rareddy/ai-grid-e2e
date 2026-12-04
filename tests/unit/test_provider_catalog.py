"""Offline U-CPA inventory prerequisites for CPA-GIT-03/RHAI-19924 (P0/Auto)
and CPA-GIT-11/RHAI-19921 (P0/Auto). These do not execute provider UI cases
CPA-UI-09 (P1/Partial/OQ-9) or CPA-UI-12/RHAI-19922 (P0/Partial/OQ-9).
"""

import copy
import json

import httpx
import pytest

from ai_grid_e2e import connections
from ai_grid_e2e import provider_access as provider_cli
from ai_grid_e2e.catalog_cli import enum_label, print_catalog
from ai_grid_e2e.cli import main, parser

MODEL = {
    "id": "qe-model",
    "spec": {"model": {"uri": "hf://org/model"}},
    "status": {"phase": "MODEL_PHASE_PENDING"},
}
SUBSCRIPTION = {
    "id": "qe-standard",
    "spec": {
        "organization": {"id": "org-a"},
        "owner": {"groups": ["research", "engineering"]},
        "modelRefs": [
            {"name": "qe-model", "tokenRateLimits": [{"limit": "1000", "window": "1m"}]},
            {"name": "qe-unlimited", "unlimited": True},
            {"name": "qe-unknown"},
        ],
    },
    "metadata": {"annotations": {"description": "private-backend-description"}},
}


@pytest.fixture
def catalog(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_PROVIDER_TOKEN", "private-provider-token")
    state = {
        "Models": [copy.deepcopy(MODEL)],
        "Subscriptions": [copy.deepcopy(SUBSCRIPTION)],
        "requests": [],
        "status": 200,
        "reply": None,
    }

    def handle(request):
        assert request.headers["Authorization"] == "Bearer private-provider-token"
        assert not any(key.startswith("x-maas-") for key in request.headers)
        service, procedure = request.url.path.removeprefix("/ai_grid.v1.").split("/")
        payload = json.loads(request.content)
        state["requests"].append((service, procedure, payload))
        assert procedure in ("List", "Get")
        if state["status"] != 200:
            return httpx.Response(state["status"], json={"code": "permission_denied"})
        if state["reply"] is not None:
            return httpx.Response(200, json=state["reply"])
        if procedure == "Get":
            item = next((i for i in state[service] if i["id"] == payload["id"]), None)
            if item is None:
                return httpx.Response(404, json={"code": "not_found"})
            return httpx.Response(200, json={"object": item})
        items = state[service][payload["offset"] : payload["offset"] + payload["limit"]]
        return httpx.Response(
            200, json={"items": items, "size": len(items), "total": len(state[service])}
        )

    client = httpx.Client
    monkeypatch.setattr(
        connections.httpx,
        "Client",
        lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs),
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("Provider listing must not use tenant login or Keycloak discovery")

    monkeypatch.setattr("ai_grid_e2e.tenant_model_cli.settings", forbidden)
    monkeypatch.setattr("ai_grid_e2e.tenant_subscription_cli.settings", forbidden)
    monkeypatch.setattr("ai_grid_e2e.cli.keycloak_connection", forbidden)
    monkeypatch.setattr(provider_cli.discovery, "oc", forbidden)
    return state


def invoke(*args):
    return main([*args, "--as", "provider", "--provider-url", "https://provider.example.test"])


@pytest.mark.parametrize(
    ("cluster_type", "expected"),
    [
        (None, {"ingress-east", "inference-west", "combined-north", "unassigned"}),
        ("ingress", {"ingress-east", "combined-north"}),
        ("inference", {"inference-west", "combined-north"}),
        ("combined", {"combined-north"}),
    ],
)
def test_cluster_type_filter_uses_complete_provider_inventory(
    catalog, capsys, cluster_type, expected
):
    inventory = [
        {"id": "ingress-east", "metadata": {"labels": {"ai-grid/role": "ingress"}}},
        {"id": "inference-west", "metadata": {"labels": {"ai-grid/role": "inference"}}},
        {"id": "combined-north", "metadata": {"labels": {"ai-grid/role": "combined"}}},
        {"id": "unassigned"},
    ]
    # Matches on a later page must not disappear when the first page is filtered.
    catalog["Clusters"] = [{"id": f"unassigned-{i}"} for i in range(100)] + inventory
    flags = ["--type", cluster_type] if cluster_type else []
    assert invoke("list", "clusters", *flags, "-o", "json") == 0
    result = json.loads(capsys.readouterr().out)
    expected_items = [
        item for item in catalog["Clusters"] if cluster_type is None or item["id"] in expected
    ]
    assert result == expected_items
    assert catalog["requests"] == [
        ("Clusters", "List", {"offset": 0, "limit": 100}),
        ("Clusters", "List", {"offset": 100, "limit": 100}),
    ]


def test_cluster_type_filter_handles_exact_lookup_and_no_matches(catalog, capsys):
    catalog["Clusters"] = [
        {"id": "ingress-east", "metadata": {"labels": {"ai-grid/role": "ingress"}}}
    ]
    assert invoke("get", "cluster", "ingress-east", "--type", "inference", "-o", "json") == 1
    captured = capsys.readouterr()
    assert captured.out == "" and 'cluster "ingress-east" not found' in captured.err
    assert catalog["requests"] == [("Clusters", "Get", {"id": "ingress-east"})]
    assert invoke("list", "clusters", "--type", "combined") == 0
    captured = capsys.readouterr()
    assert captured.out == "" and "No resources found." in captured.err


@pytest.mark.parametrize("verb", ["get", "list"])
@pytest.mark.parametrize("kind", ["model", "models", "subscription", "subscriptions"])
def test_provider_aliases_use_provider_api_and_preserve_native_json(catalog, capsys, verb, kind):
    assert invoke(verb, kind, "-o", "json") == 0
    service = "Models" if kind.startswith("model") else "Subscriptions"
    assert json.loads(capsys.readouterr().out) == catalog[service]
    assert catalog["requests"] == [(service, "List", {"offset": 0, "limit": 100})]


def test_provider_text_shows_platform_metadata_not_tenant_readiness(catalog, capsys):
    assert invoke("get", "models") == 0
    text = capsys.readouterr().out
    assert "MODEL_PHASE_PENDING" in text and "hf://org/model" in text
    assert invoke("get", "subscriptions") == 0
    text = capsys.readouterr().out
    for value in ("org-a", "research", "engineering", "1000/1m", "unlimited", "not returned"):
        assert value in text


@pytest.mark.parametrize("kind,name", [("model", "qe-model"), ("subscription", "qe-standard")])
def test_exact_lookup_uses_get_without_listing_other_resources(catalog, capsys, kind, name):
    assert invoke("get", kind, name, "-o", "json") == 0
    assert json.loads(capsys.readouterr().out)["id"] == name
    assert len(catalog["requests"]) == 1 and catalog["requests"][0][1:] == ("Get", {"id": name})
    assert invoke("get", kind, "missing") == 1
    captured = capsys.readouterr()
    assert not captured.out and f'{kind} "missing" not found' in captured.err


def test_all_pages_are_read_without_paging_the_display(catalog, capsys):
    catalog["Models"] = [{"id": f"model-{n}", "spec": {}} for n in range(205)]
    assert invoke("get", "models", "-o", "json") == 0
    assert json.loads(capsys.readouterr().out) == catalog["Models"]
    assert [r[2]["offset"] for r in catalog["requests"]] == [0, 100, 200]


def test_duplicates_are_preserved(catalog, capsys):
    catalog["Models"] *= 2
    assert invoke("get", "models", "-o", "json") == 0
    assert json.loads(capsys.readouterr().out) == [MODEL, MODEL]


@pytest.mark.parametrize("output", ["text", "json"])
def test_empty_inventory_is_explicit(catalog, capsys, output):
    catalog["Models"] = []
    assert invoke("get", "models", "-o", output) == 0
    captured = capsys.readouterr()
    if output == "json":
        assert json.loads(captured.out) == []
    else:
        assert captured.out == "" and captured.err == "No resources found.\n"


@pytest.mark.parametrize("status", [401, 403, 404, 500])
def test_provider_errors_do_not_fall_back_to_tenant(catalog, capsys, status):
    catalog["status"] = status
    assert invoke("get", "subscriptions") == 1
    captured = capsys.readouterr()
    assert not captured.out and f"HTTP {status}" in captured.err


@pytest.mark.parametrize(
    "reply",
    [
        {"items": "bad"},
        {"items": [None]},
        {"items": [{}]},
        {"items": [{"id": "m", "spec": None}]},
        {"items": [MODEL], "size": 1, "total": 2},
        {"items": [MODEL], "size": 2, "total": 1},
        {"items": [], "total": "1"},
    ],
)
def test_invalid_or_partial_response_is_not_empty_success(catalog, capsys, reply):
    catalog["reply"] = reply
    assert invoke("get", "models") == 1
    captured = capsys.readouterr()
    assert not captured.out and "Error:" in captured.err


@pytest.mark.parametrize("reply", [{}, {"object": None}, {"object": {"id": "different"}}])
def test_invalid_exact_response_is_rejected(catalog, capsys, reply):
    catalog["reply"] = reply
    assert invoke("get", "model", "qe-model") == 1
    assert not capsys.readouterr().out


@pytest.mark.parametrize(
    "flags",
    [
        ["--session", "alice"],
        ["--user-token-env", "USER_TOKEN"],
        ["--tenant-url", "https://tenant.test"],
        ["--insecure"],
    ],
)
def test_provider_selection_rejects_tenant_flags_before_connecting(catalog, capsys, flags):
    assert invoke("get", "models", *flags) == 1
    assert not catalog["requests"]
    assert "do not apply to --as provider" in capsys.readouterr().err


def test_tenant_default_rejects_provider_flags_instead_of_ignoring_identity(catalog, capsys):
    assert parser().parse_args(["get", "models"]).access == "tenant"
    assert main(["get", "models", "--provider-url", "https://provider.test"]) == 1
    assert not catalog["requests"]
    assert "do not apply to --as tenant" in capsys.readouterr().err


def test_missing_provider_credential_never_uses_tenant_credential(catalog, monkeypatch, capsys):
    monkeypatch.delenv("AI_GRID_PROVIDER_TOKEN")
    monkeypatch.setenv("AI_GRID_USER_TOKEN", "tenant-token")
    assert invoke("get", "models") == 1
    assert not catalog["requests"]
    assert "OpenShift provider-console token" in capsys.readouterr().err


def test_audit_replay_selects_provider_and_excludes_secrets_and_bodies(catalog, tmp_path):
    assert invoke("get", "subscriptions", "-o", "json") == 0
    logs = "".join(file.read_text() for file in (tmp_path / ".logs").glob("*.log"))
    assert "private-provider-token" not in logs and "private-backend-description" not in logs
    events = [json.loads(line) for line in logs.splitlines()]
    replay = next(e["replay_argv"] for e in events if e["event"] == "execution")
    assert parser().parse_args(replay[1:]).access == "provider"
    assert any(e["event"] == "provider_catalog_listed" for e in events)
    assert not (tmp_path / ".state").exists() and not (tmp_path / ".secrets").exists()


@pytest.mark.parametrize("verb", ["get", "list"])
@pytest.mark.parametrize("kind", ["organization", "organizations"])
def test_organization_inventory_defaults_to_provider_and_supports_names(
    catalog, capsys, verb, kind
):
    catalog["Tenants"] = [
        {"id": "org-a", "metadata": {"name": "Company A"}, "spec": {"domains": ["a.test"]}}
    ]
    flags = ["--provider-url", "https://provider.example.test"]
    assert main([verb, kind, *flags, "-o", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == catalog["Tenants"]
    assert main([verb, kind, "Company A", *flags]) == 0
    assert "Company A" in capsys.readouterr().out
    assert all(
        service == "Tenants" and procedure == "List"
        for service, procedure, _ in catalog["requests"]
    )
    with pytest.raises(SystemExit):
        parser().parse_args([verb, kind, "--as", "tenant"])


def test_organization_lookup_rejects_ambiguous_names(catalog, capsys):
    catalog["Tenants"] = [
        {"id": "a", "metadata": {"name": "Duplicate"}},
        {"id": "b", "metadata": {"name": "Duplicate"}},
    ]
    assert invoke("get", "organization", "Duplicate") == 1
    assert "ambiguous" in capsys.readouterr().err


def test_organization_display_name_replay_uses_stable_uuid(catalog, tmp_path):
    catalog["Tenants"] = [{"id": "org-a", "metadata": {"name": "Company A"}}]
    assert invoke("get", "organization", "Company A") == 0
    events = [
        json.loads(line)
        for file in (tmp_path / ".logs").glob("*.log")
        for line in file.read_text().splitlines()
    ]
    command = next(e["replay_argv"] for e in events if e["event"] == "execution")
    args = parser().parse_args(command[1:])
    assert args.name == "org-a" and args.access == "provider"


def test_model_list_shows_state_maas_and_message(capsys):
    model = {
        "id": "qe-m1",
        "spec": {"model": {"uri": "hf://org/model"}},
        "status": {
            "phase": "PHASE_READY",
            "state": "MODEL_STATE_READY",
            "maas": "MODEL_MAAS_STATE_UNAVAILABLE",
            "message": "serving",
            "maasMessage": "no placed cluster serves qe-m1",
        },
    }
    print_catalog([model, {"id": "qe-m2", "spec": {}, "status": {}}], "Models", "text")
    header, first, second = capsys.readouterr().out.splitlines()
    assert header.split() == ["MODEL", "PHASE", "STATE", "MAAS", "ARTIFACT", "MESSAGE"]
    assert first.split()[:5] == ["qe-m1", "PHASE_READY", "READY", "UNAVAILABLE", "hf://org/model"]
    assert first.endswith("no placed cluster serves qe-m1")
    assert second.split() == ["qe-m2", "unknown", "-", "-", "-", "-"]
    assert enum_label("MODEL_STATE_UNSPECIFIED", "MODEL_STATE_") == "-"
