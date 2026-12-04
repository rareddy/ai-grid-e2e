"""Usage-log queries and recorded-token aggregation through a Perses relay.

The provider path uses CPA's relay with provider credentials; the tenant path uses
the portal's Perses proxy as the signed-in user, where maas-api restricts results
to the caller's organization (and, for the own-usage datasource, to the caller).
Never direct Loki access.
"""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from ai_grid_e2e.environment import Environment
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.provider import Provider

GROUPS = {
    "model": "model",
    "organization": "organization_id",
    "user": "user_id",
    "subscription": "subscription",
    "cluster": "cluster_name",
}
FIELDS = {
    "model",
    "organization_id",
    "user_id",
    "subscription",
    "cluster_name",
    "response_type",
    "response_code",
    "tokens_total",
    "tokens_prompt",
    "tokens_completion",
    "key_name",
}
TOKENS = ("tokens_total", "tokens_prompt", "tokens_completion")


def segment(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", value):
        raise AgError("Invalid monitoring project/datasource name.")
    return value


def duration(value: str) -> int:
    match = re.fullmatch(r"([1-9][0-9]{0,6})(s|m|h|d|w)", value)
    if not match:
        raise AgError("--since needs a positive duration such as 30m, 1h or 1d.")
    amount, unit = match.groups()
    seconds = int(amount) * {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[unit]
    if seconds > 604800:
        raise AgError("Usage windows are limited to 7 days; narrow the query.")
    return seconds


def timestamp(value: str) -> datetime:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})", value):
        raise AgError("Use RFC3339 timestamps with timezone and whole-second precision.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise AgError("Use RFC3339 timestamps with timezone and whole-second precision.") from None
    if parsed.tzinfo is None or parsed.microsecond:
        raise AgError("Use RFC3339 timestamps with timezone and whole-second precision.")
    return parsed.astimezone(UTC)


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime

    @classmethod
    def resolve(cls, since: str | None, start: str | None, end: str | None) -> "Window":
        if since is not None and start is not None:
            raise AgError("Select --since or --start, not both.")
        last = timestamp(end) if end else datetime.now(UTC).replace(microsecond=0)
        first = timestamp(start) if start else last - timedelta(seconds=duration(since or "1h"))
        if not 0 < (last - first).total_seconds() <= 604800:
            raise AgError("Usage window must be positive and no longer than 7 days.")
        return cls(first, last)

    def describe(self) -> dict[str, str]:
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "bounds": "(start,end]",
        }


def selector(filters: dict[str, str], *, hits: bool = False) -> str:
    labels = {"service_name": "models-as-a-service"}
    pipeline = ""
    for field, value in sorted(filters.items()):
        if field not in set(GROUPS.values()) or not isinstance(value, str) or not value.strip():
            raise AgError("Usage filters must be nonempty exact supported field values.")
        if len(value) > 512 or any(ord(c) < 32 for c in value):
            raise AgError(
                "Usage filters must be at most 512 characters without control characters."
            )
        if field == "user_id":
            pipeline += " | user_id=" + json.dumps(value, ensure_ascii=True)
        else:
            labels[field] = value
    if hits:
        labels["response_type"] = "hit"
    return (
        "{"
        + ",".join(f"{k}={json.dumps(v, ensure_ascii=True)}" for k, v in labels.items())
        + "}"
        + pipeline
    )


class MonitoringSource(Protocol):
    def monitoring_get(self, path: str, params: dict[str, str] | None = None) -> Any: ...


TENANT_SCOPES = ("own", "organization")


class Usage:
    def __init__(self, provider: MonitoringSource, project: str, datasource: str) -> None:
        self.provider = provider
        self.project, self.datasource = segment(project), segment(datasource)
        self.path = (
            f"/perses/api/proxy/projects/{self.project}/datasources/{self.datasource}/loki/api/v1"
        )

    @classmethod
    def discover(
        cls,
        provider: Provider,
        requested: str | None = None,
        *,
        environment: Environment | None = None,
    ) -> "Usage":
        """Select the datasource: ``requested``, else the environment's
        ``provider.usage-datasource``, else the only Loki datasource exposed."""
        if not requested and environment is not None:
            requested = environment.provider.get("usage_datasource")
        config = provider.monitoring_get("/api/v1/config")
        try:
            monitoring = config["data"]["monitoring"]
            if monitoring["enabled"] is not True:
                raise AgError(
                    "Provider monitoring is disabled; configure the console's Perses relay."
                )
            project = segment(monitoring["persesProject"])
        except (KeyError, TypeError):
            raise AgError("Provider did not return its monitoring configuration.") from None
        sources = provider.monitoring_get(f"/perses/api/api/v1/projects/{project}/datasources")
        if not isinstance(sources, list):
            raise AgError("Provider returned invalid monitoring datasource metadata.")
        names = []
        for source in sources:
            try:
                if source["spec"]["plugin"]["kind"] == "LokiDatasource":
                    names.append(segment(source["metadata"]["name"]))
            except (KeyError, TypeError):
                raise AgError("Provider returned invalid monitoring datasource metadata.") from None
        if not names:
            raise AgError("No Loki datasource is exposed in the configured provider project.")
        if requested and requested not in names:
            raise AgError(
                f"Datasource {requested!r} (--datasource or provider.usage-datasource) is not "
                "an exposed Loki datasource in the provider project: " + ", ".join(sorted(names))
            )
        if not requested and len(names) != 1:
            raise AgError(
                "Select --datasource (or set provider.usage-datasource) from the available "
                "Loki datasources: " + ", ".join(sorted(names))
            )
        return cls(provider, project, requested or names[0])

    @classmethod
    def discover_tenant(cls, api: Any, scope: str = "own") -> "Usage":
        """Select the datasource the portal uses for this signed-in user.

        The MaaS UI backend's ``/usage-dashboards`` returns the user's usage dashboard
        and, for organization admins only, the admin dashboard after it (odh-dashboard
        packages/maas/bff usage_dashboards.go). Each queries one Loki datasource.
        """
        if scope not in TENANT_SCOPES:
            raise AgError("Usage --scope must be own or organization.")
        dashboards = api.request("GET", "/usage-dashboards")
        if not isinstance(dashboards, list) or not dashboards:
            raise AgError("The portal returned no usage dashboards for this user.")
        index = 0 if scope == "own" else 1
        if index >= len(dashboards):
            raise AgError(
                "Organization usage needs an organization admin; "
                "this user gets only their own usage (--scope own)."
            )
        dashboard = dashboards[index]
        try:
            project = segment(dashboard["metadata"]["project"])
        except (KeyError, TypeError):
            raise AgError("The portal returned invalid usage dashboard metadata.") from None
        names: set[str] = set()

        def collect(value: Any) -> None:
            if isinstance(value, dict):
                source = value.get("datasource")
                if isinstance(source, dict) and source.get("kind") == "LokiDatasource":
                    names.add(str(source.get("name")))
                for item in value.values():
                    collect(item)
            elif isinstance(value, list):
                for item in value:
                    collect(item)

        collect(dashboard.get("spec"))
        if len(names) != 1:
            raise AgError(
                "The portal usage dashboard does not name exactly one Loki datasource; "
                "tenant usage can't be read."
            )
        return cls(api, project, names.pop())

    def query(self, method: str, params: dict[str, str], expected: str) -> list[dict[str, Any]]:
        response = self.provider.monitoring_get(self.path + "/" + method, params)
        try:
            data = response["data"]
            if response["status"] != "success" or response.get("warnings") or response.get("infos"):
                raise AgError("Usage query failed or returned warnings; results may be incomplete.")
            if data["resultType"] != expected or not isinstance(data["result"], list):
                raise AgError("Provider returned an unexpected usage query result.")
            result = data["result"]
            if len(result) > 5000 or any(not isinstance(row, dict) for row in result):
                raise AgError("Usage query result is invalid or too large; narrow the query.")
            return result
        except (TypeError, KeyError):
            raise AgError("Provider returned an invalid usage query response.") from None

    def summary(
        self, window: Window, filters: dict[str, str], groups: list[str]
    ) -> list[dict[str, Any]]:
        if len(set(groups)) != len(groups) or any(group not in GROUPS for group in groups):
            raise AgError("Select distinct supported usage grouping fields.")
        labels = [GROUPS[g] for g in groups] + ["response_type"]
        grouping = ",".join(labels)
        period = str(int((window.end - window.start).total_seconds())) + "s"
        # Loki range aggregations use (start,end]. All four queries share this fixed window.
        moment = str(int(window.end.timestamp()) * 1_000_000_000)
        rows: dict[tuple[str, ...], dict[str, Any]] = {}
        for field in ("requests", *TOKENS):
            selection = selector(filters, hits=field != "requests")
            aggregate = (
                f"count_over_time({selection}[{period}])"
                if field == "requests"
                else f'sum_over_time({selection} | unwrap {field} | __error__="" [{period}])'
            )
            expression = f"sum by ({grouping}) ({aggregate})"
            result = self.query("query", {"query": expression, "time": moment}, "vector")
            seen = set()
            for item in result:
                try:
                    metric, sample = item["metric"], item["value"]
                    if (
                        not isinstance(metric, dict)
                        or not isinstance(sample, list)
                        or len(sample) != 2
                    ):
                        raise ValueError
                    key = tuple(metric.get(label, "") for label in labels)
                    if any(not isinstance(v, str) for v in key) or key in seen:
                        raise ValueError
                    seen.add(key)
                    if not isinstance(sample[1], str) or len(sample[1]) > 64:
                        raise ValueError
                    number = Decimal(sample[1])
                    if not number.is_finite() or number < 0 or number != number.to_integral_value():
                        raise ValueError
                    if number > Decimal("1e30"):
                        raise ValueError
                    if field == "requests":
                        rows[key] = {
                            **dict(zip(labels, key, strict=True)),
                            "requests": int(number),
                            **dict.fromkeys(TOKENS),
                        }
                    elif key not in rows:
                        raise AgError("Usage changed between aggregation queries; retry the read.")
                    else:
                        rows[key][field] = int(number)
                except (KeyError, TypeError, ValueError, OverflowError, InvalidOperation):
                    raise AgError("Provider returned invalid usage metric samples.") from None
        return [rows[key] for key in sorted(rows)]

    def logs(
        self, window: Window, filters: dict[str, str], limit: int
    ) -> tuple[list[dict[str, Any]], bool]:
        if not 1 <= limit <= 1000:
            raise AgError("Usage log --limit must be between 1 and 1000.")
        start = int(window.start.timestamp()) * 1_000_000_000
        end = int(window.end.timestamp()) * 1_000_000_000
        streams = self.query(
            "query_range",
            {
                "query": selector(filters),
                "start": str(start + 1),
                "end": str(end),
                "limit": str(limit + 1),
                "direction": "backward",
            },
            "streams",
        )
        result: list[dict[str, Any]] = []
        for stream in streams:
            try:
                labels, entries = stream["stream"], stream["values"]
                if not isinstance(labels, dict) or not isinstance(entries, list):
                    raise ValueError
                for entry in entries:
                    if not isinstance(entry, list) or len(entry) not in (2, 3):
                        raise ValueError
                    nanos = int(entry[0])
                    if not isinstance(entry[0], str) or not start < nanos <= end:
                        raise ValueError
                    metadata = entry[2] if len(entry) == 3 else {}
                    if not isinstance(metadata, dict):
                        raise ValueError
                    # The raw log line may contain URLs, prompts or credentials. Never return it.
                    attributes = {**labels, **metadata}
                    selected = {key: attributes[key] for key in sorted(FIELDS) if key in attributes}
                    if any(not isinstance(value, str) for value in selected.values()):
                        raise ValueError
                    result.append({"timestamp_ns": entry[0], **selected})
                    if len(result) > limit + 1:
                        raise ValueError
            except (KeyError, TypeError, ValueError, OverflowError):
                raise AgError("Provider returned invalid usage log records.") from None
        result.sort(key=lambda row: int(row["timestamp_ns"]), reverse=True)
        return result[:limit], len(result) > limit
