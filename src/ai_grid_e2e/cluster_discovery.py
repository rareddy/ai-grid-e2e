"""Cluster discovery shared by all identity families, plus the oc runner for owned writes."""

import json
import subprocess
from collections.abc import Callable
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


def oc(
    arguments: list[str],
    context: str | None = None,
    kubeconfig: str | None = None,
    *,
    stdin: str | None = None,
) -> str:
    """Run oc; ``stdin`` carries documents (and any secret bytes) outside argv and audit."""
    command = ["oc"]
    if context:
        command += ["--context", context]
    if kubeconfig:
        command += ["--kubeconfig", kubeconfig]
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
            f"Cluster command failed ({category}) on context {context or 'current'}: "
            f"{describe(arguments)}; {hint}."
        )
    return result.stdout.strip()


def current_context() -> str:
    context = oc(["config", "current-context"])
    if not context:
        raise AgError("No current OpenShift context; configure a context or URL.")
    return context


def get(
    context: str,
    namespace: str,
    kind: str,
    name: str,
    kubeconfig: str | None = None,
) -> dict[str, Any]:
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
                context,
                kubeconfig,
            )
        )
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except ValueError:
        raise AgError("Cluster returned unexpected resource JSON.") from None


def discover_url(
    context: str,
    namespace: str,
    route: str,
    kubeconfig: str | None = None,
) -> str:
    identity = oc(
        [
            "config",
            "view",
            "--minify",
            "-o",
            "jsonpath={.clusters[0].cluster.insecure-skip-tls-verify}",
        ],
        context,
        kubeconfig,
    )
    if identity.lower() == "true":
        raise AgError("The selected cluster context disables TLS verification; configure CA trust.")
    resource = get(context, namespace, "route", route, kubeconfig)
    spec = resource.get("spec", {})
    if not spec.get("tls") or not spec.get("host"):
        raise AgError("Route must have an HTTPS host and TLS configuration.")
    return base_url("https://" + spec["host"] + spec.get("path", ""))


def tenant_gateway(
    context: str, *, read_routes: Callable[[list[str], str], str] | None = None
) -> str | None:
    reader = read_routes or oc
    try:
        routes = json.loads(reader(["get", "httproutes", "-A", "-o", "json"], context))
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
    context: str,
    namespace: str,
    route: str,
    kubeconfig: str | None,
    expected_url: str | None,
    *,
    field: str = "url",
    read_route: Callable[[str, str, str, str | None], str] | None = None,
) -> str:
    discovered = (read_route or discover_url)(context, namespace, route, kubeconfig)
    if expected_url and base_url(expected_url) != discovered:
        raise ConfigError("Configured URL differs from the selected context's Route.", field=field)
    return discovered
