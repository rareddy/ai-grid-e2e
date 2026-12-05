"""Cluster discovery shared by all identity families, plus the oc runner for owned writes."""

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from ai_grid_e2e.audit import event
from ai_grid_e2e.errors import AgError, ConfigError, TransportError


def base_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise AgError("Use an HTTPS base URL without credentials, query, or fragment.")
    if parsed.path.rstrip("/").endswith("/admin") or "/realms/" in parsed.path:
        raise AgError("Use the base URL, not an admin or realm URL.")
    return value.rstrip("/")


UNKNOWN_HINT = (
    "check context login, resource names and RBAC, or retry if the cluster was briefly unreachable"
)


def describe(arguments: list[str]) -> str:
    """The oc operation for messages: verb, kind, name and namespace (no flags or values)."""
    words: list[str] = []
    namespace = None
    rest = iter(arguments)
    for word in rest:
        if word in ("-n", "--namespace"):
            namespace = next(rest, None)
        elif word.startswith(("--namespace=", "-n=")):
            namespace = word.split("=", 1)[1]
        elif word in ("-o", "--output", "-f", "--filename", "-p", "--patch"):
            next(rest, None)
        elif not word.startswith("-") and len(words) < 3:
            words.append(word)
    text = "oc " + " ".join(words)
    return text + (f" in namespace {namespace}" if namespace else "")


@dataclass(frozen=True)
class ClusterAccess:
    """One verified kubeconfig context that the environment file names.

    Build it only with ``Environment.access``/``cluster_access``: ``ag`` reaches no
    cluster context the environment file does not list. Access itself (the
    kubeconfig's login) is prepared outside ``ag``.
    """

    name: str
    context: str
    kubeconfig: str | None = field(default=None, repr=False)

    def flags(self) -> list[str]:
        result = ["--context", self.context]
        return result + (["--kubeconfig", self.kubeconfig] if self.kubeconfig else [])


def oc(arguments: list[str], access: ClusterAccess, *, stdin: str | None = None) -> str:
    """Run oc; ``stdin`` carries documents (and any secret bytes) outside argv and audit."""
    command = ["oc", *access.flags()]
    # Commands contain credential references only; never record stdin or command output.
    event("subprocess_start", argv=[*command, *arguments])
    try:
        result = subprocess.run(
            [*command, *arguments],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=40,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        event("subprocess_error", executable="oc")
        raise AgError(
            "oc unavailable or timed out; check installation and cluster access."
        ) from None
    event("subprocess_end", executable="oc", exit_code=result.returncode)
    if result.returncode:
        detail = result.stderr.casefold()
        category = next(
            (
                code
                for code, fragments in (
                    ("unauthorized", ("unauthorized", "must be logged in")),
                    ("forbidden", ("forbidden",)),
                    ("not_found", ("notfound", "not found")),
                    ("timeout", ("timeout", "timed out")),
                    ("connection", ("connection refused", "unable to connect", "no such host")),
                )
                if any(fragment in detail for fragment in fragments)
            ),
            "unknown",
        )
        event("cluster_read_failure", category=category)
        hint = {
            "unauthorized": "log in to the context again",
            "forbidden": "check RBAC for this user",
            "not_found": "check the resource name and namespace",
            "timeout": "the cluster may be briefly unreachable; retry",
            "connection": "the cluster may be briefly unreachable; retry",
        }.get(category, UNKNOWN_HINT)
        raise TransportError(
            f"Cluster command failed ({category}) on context {access.context}: "
            f"{describe(arguments)}; {hint}."
        )
    return result.stdout.strip()


def get(access: ClusterAccess, namespace: str, kind: str, name: str) -> dict[str, Any]:
    try:
        result = json.loads(
            oc(
                [
                    "get",
                    kind,
                    name,
                    "-n",
                    namespace,
                    "-o",
                    "json",
                    "--request-timeout=30s",
                ],
                access,
            )
        )
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except ValueError:
        raise AgError("Cluster returned unexpected resource JSON.") from None


def discover_url(access: ClusterAccess, namespace: str, route: str) -> str:
    identity = oc(
        [
            "config",
            "view",
            "--minify",
            "-o",
            "jsonpath={.clusters[0].cluster.insecure-skip-tls-verify}",
        ],
        access,
    )
    if identity.lower() == "true":
        raise AgError("The selected cluster context disables TLS verification; configure CA trust.")
    resource = get(access, namespace, "route", route)
    spec = resource.get("spec", {})
    if not spec.get("tls") or not spec.get("host"):
        raise AgError("Route must have an HTTPS host and TLS configuration.")
    return base_url("https://" + spec["host"] + spec.get("path", ""))


def tenant_gateway(
    access: ClusterAccess, *, read_routes: Callable[[list[str], ClusterAccess], str] | None = None
) -> str | None:
    reader = read_routes or oc
    try:
        routes = json.loads(reader(["get", "httproutes", "-A", "-o", "json"], access))
        hosts = {
            host
            for item in routes["items"]
            if any(
                match.get("path", {}).get("value", "").startswith("/maas-api")
                for rule in item.get("spec", {}).get("rules", [])
                for match in rule.get("matches", [])
            )
            for host in item.get("spec", {}).get("hostnames", [])
            if "*" not in host
        }
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ConfigError(
            "Cannot parse tenant gateway routing; check discovery context.",
            field="tenant.discovery-context",
        ) from None
    return "https://" + hosts.pop() if len(hosts) == 1 else None


def verify_route(
    access: ClusterAccess,
    namespace: str,
    route: str,
    expected_url: str | None,
    *,
    setting: str = "url",
    read_route: Callable[[ClusterAccess, str, str], str] | None = None,
) -> str:
    discovered = (read_route or discover_url)(access, namespace, route)
    if expected_url and base_url(expected_url) != discovered:
        raise ConfigError(
            "Configured URL differs from the selected context's Route.", field=setting
        )
    return discovered
