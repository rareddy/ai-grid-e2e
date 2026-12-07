"""CPA support-code checks for UA-01/RHAI-17191 (P0/Partial, OQ-2/OQ-11)
and UA-02 (P1/Auto). Not live accounting, UI, isolation or attribution acceptance.
"""

import json
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
import yaml

from ai_grid_e2e import connections, usage_cli
from ai_grid_e2e.audit import safe_argv
from ai_grid_e2e.cli import main, parser
from ai_grid_e2e.environment import Environment
from ai_grid_e2e.errors import AgError, ConfigError
from ai_grid_e2e.keycloak.transport import KeycloakError
from ai_grid_e2e.provider import Provider
from ai_grid_e2e.usage import Usage, Window, selector

START = "2026-11-08T18:00:00Z"
END = "2026-11-08T19:00:00Z"
FIRST = 1794160800000000000
LAST = 1794164400000000000


def datasource(name="usage", kind="LokiDatasource"):
    return {"metadata": {"name": name}, "spec": {"plugin": {"kind": kind}}}


@pytest.fixture
def usage_api(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_GRID_PROVIDER_TOKEN", "private-provider-token")
    state = {
        "calls": [],
        "config": {"data": {"monitoring": {"enabled": True, "persesProject": "monitoring"}}},
        "sources": [datasource()],
        "status": 200,
        "warnings": [],
        "override": None,
        "entries": [],
        "missing_tokens": False,
    }

    def forbidden(*args, **kwargs):
        pytest.fail("Usage must use only the CPA HTTP surface, with no tenant/directory fallback")

    monkeypatch.setattr("ai_grid_e2e.tenant_auth.user_connection", forbidden)
    monkeypatch.setattr("ai_grid_e2e.cluster_discovery.oc", forbidden)

    def handle(request):
        assert request.method == "GET"
        assert request.url.host == "provider.test"
        assert request.headers["authorization"] == "Bearer private-provider-token"
        state["calls"].append(request)
        path = request.url.path
        if path == "/api/v1/config":
            return httpx.Response(200, json=state["config"])
        if path == "/perses/api/api/v1/projects/monitoring/datasources":
            return httpx.Response(200, json=state["sources"])
        assert path.startswith(
            "/perses/api/proxy/projects/monitoring/datasources/usage/loki/api/v1/"
        )
        if state["status"] != 200:
            return httpx.Response(state["status"], text="private-response-body")
        if state["override"] is not None:
            return httpx.Response(200, json=state["override"])
        if path.endswith("query_range"):
            result = [
                {
                    "stream": {"model": "smollm", "response_type": "hit", "unknown": "private"},
                    "values": state["entries"],
                }
            ]
            result_type = "streams"
        else:
            expression = request.url.params["query"]
            if "count_over_time" in expression:
                result = [
                    {"metric": {"model": "smollm", "response_type": r}, "value": [1, str(n)]}
                    for r, n in (("hit", 2), ("rate_limit", 1))
                ]
            elif state["missing_tokens"]:
                result = []
            else:
                value = (
                    "43"
                    if "unwrap tokens_total" in expression
                    else "35"
                    if "unwrap tokens_prompt" in expression
                    else "8"
                )
                result = [
                    {"metric": {"model": "smollm", "response_type": "hit"}, "value": [1, value]}
                ]
            result_type = "vector"
        return httpx.Response(
            200,
            json={
                "status": "success",
                "warnings": state["warnings"],
                "data": {"resultType": result_type, "result": result},
            },
        )

    client = httpx.Client
    monkeypatch.setattr(
        connections.httpx,
        "Client",
        lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs),
    )
    return state


def command(*flags, verb="get"):
    return main(
        [
            verb,
            "usage",
            "--provider-url",
            "https://provider.test",
            "--start",
            START,
            "--end",
            END,
            "-o",
            "json",
            *flags,
        ]
    )


@pytest.mark.parametrize("flags", [[], ["--summary"]])
@pytest.mark.parametrize("verb", ["get", "list"])
def test_provider_summary_full_window_and_missing_denial_tokens(
    usage_api, capsys, tmp_path, flags, verb
):
    assert command(*flags, verb=verb) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["view"] == "summary"
    hit, denied = result["rows"]
    assert hit == {
        "model": "smollm",
        "response_type": "hit",
        "requests": 2,
        "tokens_total": 43,
        "tokens_prompt": 35,
        "tokens_completion": 8,
    }
    assert denied["requests"] == 1 and denied["tokens_total"] is None
    assert result["bounds"] == "(start,end]" and not result["truncated"]
    queries = usage_api["calls"][2:]
    assert len(queries) == 4
    assert all(q.url.params["time"] == str(LAST) for q in queries)
    assert all("[3600s]" in q.url.params["query"] for q in queries)
    assert all("limit" not in q.url.params for q in queries)
    audit = next((tmp_path / ".logs").glob("*.log")).read_text()
    assert "private-provider-token" not in audit
    assert "sum_over_time" not in audit
    assert "tokens_total" not in audit
    events = [json.loads(line) for line in audit.splitlines()]
    executions = [e["replay_argv"] for e in events if e["event"] == "execution"]
    assert len(executions) == 1  # one replay per invocation: the resolved window
    replay = executions[0]
    args = parser().parse_args(replay[1:])
    assert args.start == "2026-11-08T18:00:00+00:00" and args.datasource == "usage"
    assert args.summary is True


def test_missing_token_samples_remain_null(usage_api, capsys):
    usage_api["missing_tokens"] = True
    assert command("--summary") == 0
    rows = json.loads(capsys.readouterr().out)["rows"]
    assert rows[0]["requests"] == 2 and rows[0]["tokens_total"] is None


def test_integer_metric_samples_are_not_rounded_by_the_client(usage_api, capsys):
    usage_api["override"] = {
        "status": "success",
        "data": {
            "resultType": "vector",
            "result": [
                {
                    "metric": {"model": "smollm", "response_type": "hit"},
                    "value": [1, "9007199254740993"],
                },
            ],
        },
    }
    assert command("--summary") == 0
    row = json.loads(capsys.readouterr().out)["rows"][0]
    assert row["requests"] == 9007199254740993
    assert row["tokens_total"] == 9007199254740993


def test_log_truncation_sorting_and_sensitive_field_allowlist(usage_api, capsys, tmp_path):
    usage_api["entries"] = [
        [
            str(LAST - 3),
            "private-body-1",
            {"user_id": "alice", "tokens_total": "43", "token": "private-token"},
        ],
        [str(LAST - 1), "private-body-2", {"user_id": "bob"}],
        [str(LAST - 2), "private-body-3", {}],
    ]
    assert command("--limit", "2") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["truncated"] is True and len(result["rows"]) == 2
    assert result["view"] == "logs"
    assert result["rows"][0]["user_id"] == "bob"
    assert "private" not in json.dumps(result)
    query = usage_api["calls"][-1].url.params
    assert query["limit"] == "3" and query["start"] == str(FIRST + 1)
    audit = next((tmp_path / ".logs").glob("*.log")).read_text()
    assert all(value not in audit for value in ("private-body", "private-token", "alice", "bob"))
    events = [json.loads(line) for line in audit.splitlines()]
    replay = [e["replay_argv"] for e in events if e["event"] == "execution"][-1]
    args = parser().parse_args(replay[1:])
    assert not args.summary and args.limit == 2


def test_filter_escaping_and_group_by(usage_api):
    value = 'smol"} | drop user_id #'
    assert (
        command(
            "--model",
            value,
            "--user-id",
            "alice",
            "--group-by",
            "user",
            "--group-by",
            "model",
        )
        == 0
    )
    query = usage_api["calls"][-1].url.params["query"]
    assert "sum by (user_id,model,response_type)" in query
    assert "model=" + json.dumps(value) in query
    assert '| user_id="alice"' in query


@pytest.mark.parametrize("status", [302, 401, 403, 404, 500])
def test_error_status_is_sanitized_without_fallback(usage_api, capsys, status):
    usage_api["status"] = status
    assert command() == 1
    output = capsys.readouterr()
    assert not output.out and f"HTTP {status}" in output.err
    assert "private-response-body" not in output.err
    assert len(usage_api["calls"]) == 3


def test_warning_cannot_silently_produce_partial_totals(usage_api, capsys):
    usage_api["warnings"] = ["private-backend-warning"]
    assert command() == 1
    output = capsys.readouterr()
    assert not output.out and "incomplete" in output.err
    assert "private-backend-warning" not in output.err


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"status": "error", "error": "private-query"},
        {"status": "success", "data": {"resultType": "streams", "result": []}},
        {
            "status": "success",
            "data": {"resultType": "vector", "result": [{"metric": {}, "value": [1, "NaN"]}]},
        },
        {
            "status": "success",
            "data": {"resultType": "vector", "result": [{"metric": {}, "value": [1, "-1"]}]},
        },
    ],
)
def test_malformed_query_results_fail_safely(usage_api, capsys, response):
    usage_api["override"] = response
    assert command("--summary") == 1
    output = capsys.readouterr()
    assert not output.out and "private-query" not in output.err


def test_disabled_monitoring_fails_before_datasource_query(usage_api, capsys):
    usage_api["config"]["data"]["monitoring"]["enabled"] = False
    assert command() == 1
    assert "disabled" in capsys.readouterr().err
    assert len(usage_api["calls"]) == 1


def test_ambiguous_datasource_must_be_selected(usage_api, capsys):
    usage_api["sources"] = [datasource(), datasource("other")]
    assert command() == 1
    assert "--datasource" in capsys.readouterr().err
    assert len(usage_api["calls"]) == 2
    assert command("--datasource", "usage") == 0


@pytest.mark.parametrize("sources", [[], [datasource("prom", "PrometheusDatasource")], {}])
def test_missing_or_invalid_datasource_fails(usage_api, sources):
    usage_api["sources"] = sources
    assert command() == 1
    assert len(usage_api["calls"]) == 2


@pytest.mark.parametrize(
    "flags",
    [
        ["--summary", "--limit", "2"],
        ["--limit", "0"],
        ["--limit", "1001"],
        ["--limit", "2", "--group-by", "model"],
        ["--summary", "--group-by", "model", "--group-by", "model"],
        ["--model", "\n"],
    ],
)
def test_invalid_options_rejected_before_provider_access(usage_api, flags):
    assert command(*flags) == 1
    assert not usage_api["calls"]


@pytest.mark.parametrize(
    "start,end",
    [
        (END, START),
        ("2026-11-08T18:00:00", END),
        ("bad", END),
        ("2026-11-08T18:00:00.1Z", END),
        ("2026-10-08T18:00:00Z", END),
    ],
)
def test_invalid_window_rejected(start, end):
    with pytest.raises(KeycloakError):
        Window.resolve(None, start, end)


def test_relative_window_pins_end_and_supports_timezone():
    window = Window.resolve("1h", None, END)
    assert window.start == datetime(2026, 11, 8, 18, tzinfo=UTC)
    assert Window.resolve(None, "2026-11-08T13:00:00-05:00", END) == window


@pytest.mark.parametrize("since", ["0h", "-1h", "8d", "1.5h", "forever"])
def test_invalid_lookback(since):
    with pytest.raises(KeycloakError):
        Window.resolve(since, None, END)


@pytest.mark.parametrize(
    "path",
    [
        "https://evil.test/api/v1/config",
        "/metrics",
        "/ai_grid.v1.Models/Delete",
        "/perses/api/proxy/projects/../datasources/usage/loki/api/v1/query",
        "/perses/api/proxy/projects/monitoring/datasources/usage/loki/api/v1/delete",
    ],
)
def test_monitoring_transport_cannot_be_used_as_arbitrary_admin_proxy(path):
    def forbidden(request):
        pytest.fail("Unsupported paths must be rejected without a request")

    with httpx.Client(
        base_url="https://provider.test", transport=httpx.MockTransport(forbidden)
    ) as http:
        with pytest.raises(KeycloakError, match="Unsupported"):
            Provider(http, "private").monitoring_get(path)


def test_audit_options_survive_replay_and_reject_raw_queries():
    raw = safe_argv(
        [
            "get",
            "usage",
            "--since",
            "1h",
            "--summary",
            "--usage-cluster",
            "ingress",
            "--group-by",
            "user",
            "--organization-id",
            "org",
            "--user-id",
            "alice",
        ]
    )
    assert "<REDACTED>" not in raw
    assert "private-query" not in str(safe_argv(["get", "usage", "--query", "private-query"]))


def test_selector_rejects_unsupported_fields():
    with pytest.raises(KeycloakError):
        selector({"arbitrary_field": "value"})


def test_provider_is_the_default_and_tenant_is_selectable():
    args = parser().parse_args(["list", "usage"])
    assert args.access == "provider" and not args.summary
    args = parser().parse_args(["get", "usage", "--as", "tenant", "--scope", "organization"])
    assert args.access == "tenant" and args.scope == "organization"


@pytest.mark.parametrize(
    "flags,message",
    [
        (["--scope", "own"], "--scope applies to --as tenant"),
        (["--session", "alice"], "do not apply to --as provider"),
        (["--as", "tenant", "--provider-url", "https://provider.test"], "do not apply"),
        (["--as", "tenant", "--datasource", "usage"], "--datasource applies to --as provider"),
    ],
)
def test_identity_options_cannot_be_mixed(usage_api, capsys, flags, message):
    assert main(["get", "usage", *flags]) == 1
    assert message in capsys.readouterr().err
    assert not usage_api["calls"]


def dashboard(name, datasources, project="monitoring"):
    panels = {
        f"p{i}": {
            "spec": {
                "queries": [
                    {
                        "spec": {
                            "plugin": {
                                "spec": {"datasource": {"kind": "LokiDatasource", "name": source}}
                            }
                        }
                    }
                ]
            }
        }
        for i, source in enumerate(datasources)
    }
    return {
        "kind": "Dashboard",
        "metadata": {"name": name, "project": project},
        "spec": {"panels": panels, "datasources": {}},
    }


class PortalUsage:
    """A signed-in portal user: usage-dashboards plus the Perses Loki proxy."""

    def __init__(self, dashboards):
        self.dashboards = dashboards
        self.paths = []
        self.identity = {"sub": "alice-subject"}
        self.origin = "https://tenant.test"

    def request(self, method, path):
        assert (method, path) == ("GET", "/usage-dashboards")
        return self.dashboards

    def monitoring_get(self, path, params=None):
        self.paths.append(path)
        expression = params["query"]
        value = "2" if "count_over_time" in expression else "52"
        return {
            "status": "success",
            "data": {
                "resultType": "vector",
                "result": [
                    {"metric": {"model": "small", "response_type": "hit"}, "value": [1, value]}
                ],
            },
        }


USER = dashboard("maas-portal-usage-logs", ["own-usage", "own-usage"])
ADMIN = dashboard("maas-portal-usage-logs-admin", ["org-usage"])


@pytest.mark.parametrize(
    "dashboards,scope,expected",
    [
        ([USER], "own", "own-usage"),
        ([USER, ADMIN], "own", "own-usage"),
        ([USER, ADMIN], "organization", "org-usage"),
    ],
)
def test_tenant_discovery_uses_the_portal_dashboard_datasource(dashboards, scope, expected):
    usage = Usage.discover_tenant(PortalUsage(dashboards), scope)
    assert (usage.project, usage.datasource) == ("monitoring", expected)


@pytest.mark.parametrize(
    "dashboards,scope,message",
    [
        ([USER], "organization", "organization admin"),
        ([], "own", "no usage dashboards"),
        ([dashboard("d", ["a", "b"])], "own", "exactly one Loki datasource"),
        ([dashboard("d", [])], "own", "exactly one Loki datasource"),
        ([USER], "everyone", "own or organization"),
    ],
)
def test_tenant_discovery_refuses_what_the_user_cannot_read(dashboards, scope, message):
    with pytest.raises(AgError, match=message):
        Usage.discover_tenant(PortalUsage(dashboards), scope)


def test_tenant_summary_queries_through_the_portal_proxy():
    portal = PortalUsage([USER])
    window = Window.resolve(None, START, END)
    rows = Usage.discover_tenant(portal, "own").summary(window, {}, ["model"])
    assert rows[0]["model"] == "small" and rows[0]["requests"] == 2
    assert rows[0]["tokens_total"] == 52
    assert all(
        path == "/perses/api/proxy/projects/monitoring/datasources/own-usage/loki/api/v1/query"
        for path in portal.paths
    )


class FakeFetch:
    def __init__(self, status=200, body=None):
        self.urls = []
        self.status, self.body = status, body or {"status": "success", "data": {"x": 1}}

    def fetch(self, url, **options):
        self.urls.append((url, options))
        return SimpleNamespace(status=self.status, json=lambda: self.body, dispose=lambda: None)


QUERY_PATH = "/perses/api/proxy/projects/monitoring/datasources/own-usage/loki/api/v1/query"


def test_tenant_transport_sends_loki_reads_through_the_portal_unwrapped():
    from ai_grid_e2e.tenant import TenantAPI

    http = FakeFetch()
    api = TenantAPI(http, "https://tenant.test", portal=True)
    # Loki's own JSON has a "data" key; it must not be unwrapped like a portal envelope.
    assert api.monitoring_get(QUERY_PATH, {"query": '{a="b"}'}) == http.body
    url, options = http.urls[0]
    assert url == "https://tenant.test/maas-portal" + QUERY_PATH + "?query=%7Ba%3D%22b%22%7D"
    assert options["method"] == "GET" and options["max_redirects"] == 0


@pytest.mark.parametrize(
    "path", ["/perses/api/api/v1/projects/p/datasources", "/api/v1/config", QUERY_PATH + "/../x"]
)
def test_tenant_transport_refuses_other_paths(path):
    from ai_grid_e2e.tenant import TenantAPI

    http = FakeFetch()
    with pytest.raises(AgError, match="Unsupported tenant usage"):
        TenantAPI(http, "https://tenant.test", portal=True).monitoring_get(path)
    assert not http.urls


def test_tenant_transport_needs_a_portal_session_and_reports_status():
    from ai_grid_e2e.tenant import TenantAPI, TenantAuthenticationError

    with pytest.raises(AgError, match="portal browser session"):
        TenantAPI(FakeFetch(), "https://tenant.test").monitoring_get(QUERY_PATH)
    with pytest.raises(TenantAuthenticationError):
        TenantAPI(FakeFetch(401), "https://t.test", portal=True).monitoring_get(QUERY_PATH)
    with pytest.raises(AgError, match="HTTP 403"):
        TenantAPI(FakeFetch(403), "https://t.test", portal=True).monitoring_get(QUERY_PATH)


def test_removed_view_option_is_rejected():
    with pytest.raises(SystemExit) as error:
        parser().parse_args(["get", "usage", "--view", "logs"])
    assert error.value.code == 2


def environment_file(tmp_path, **provider):
    path = tmp_path / "environment.yaml"
    context = {"clusters": ["hub"], "provider": provider}
    path.write_text(
        yaml.safe_dump(
            {
                "apiVersion": "ai-grid.io/v1alpha1",
                "kind": "Config",
                "current-context": "local",
                "clusters": [{"name": "hub", "cluster": {"role": "hub", "kube-context": "hub"}}],
                "contexts": [{"name": "local", "context": context}],
            }
        )
    )
    return path


class Monitoring:
    """CPA monitoring config and two exposed Loki datasources."""

    def monitoring_get(self, path, params=None):
        if path == "/api/v1/config":
            return {"data": {"monitoring": {"enabled": True, "persesProject": "usage"}}}
        return [datasource("usage-logs-all"), datasource("usage-logs-multi-tenancy")]


def test_usage_datasource_setting_is_validated(tmp_path):
    path = environment_file(tmp_path, **{"usage-datasource": "usage-logs-all"})
    assert Environment.load(path).provider["usage_datasource"] == "usage-logs-all"
    with pytest.raises(ConfigError, match="usage-datasource"):
        Environment.load(environment_file(tmp_path, **{"usage-datasource": " "}))


@pytest.mark.parametrize(
    ("requested", "expected"),
    [(None, "usage-logs-all"), ("usage-logs-multi-tenancy", "usage-logs-multi-tenancy")],
)
def test_library_discovery_uses_environment_default_unless_named(tmp_path, requested, expected):
    environment = Environment.load(
        environment_file(tmp_path, **{"usage-datasource": "usage-logs-all"})
    )
    usage = Usage.discover(Monitoring(), requested, environment=environment)
    assert usage.datasource == expected


def test_several_datasources_without_a_choice_name_both_settings():
    with pytest.raises(AgError, match="--datasource \\(or set provider.usage-datasource\\)"):
        Usage.discover(Monitoring())


def test_cli_passes_flag_and_environment_to_discovery(tmp_path, monkeypatch):
    path = environment_file(tmp_path, **{"usage-datasource": "usage-logs-all"})
    environment = Environment.load(path)
    calls = []

    @contextmanager
    def connection(_):
        yield SimpleNamespace(base="https://cpa.test")

    def discover(_provider, datasource, *, environment):
        calls.append((datasource, environment))
        raise AgError("stop after discovery")

    monkeypatch.setattr(usage_cli, "provider_connection", connection)
    monkeypatch.setattr(usage_cli.Usage, "discover", discover)
    monkeypatch.setattr(
        usage_cli,
        "resolve_provider_target",
        lambda args: SimpleNamespace(state=SimpleNamespace(environment=environment)),
    )
    args = parser().parse_args(["get", "usage", "-e", str(path), "--datasource", "other"])
    with pytest.raises(AgError, match="stop after discovery"):
        usage_cli.usage_command(args)
    assert calls == [("other", environment)]


def test_record_time_truncates_to_the_second_it_happened_in():
    from ai_grid_e2e.usage_cli import timestamp

    last_nanosecond = 1_767_225_599_999_999_999  # 2025-12-31T23:59:59.999999999Z
    assert timestamp({"timestamp_ns": str(last_nanosecond)}) == "2025-12-31T23:59:59Z"
