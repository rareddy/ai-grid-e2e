"""Resolve Keycloak placement across a user-supplied Grid topology."""

import json
from contextlib import ExitStack
from dataclasses import dataclass
from typing import Any

from ai_grid_e2e.environment import Connection, Environment, connect_cluster
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.keycloak.discovery import oc
from ai_grid_e2e.keycloak.transport import base_url


@dataclass(frozen=True)
class Target:
    connection: Connection
    namespace: str
    route: str
    url: str


def find_targets(
    environment: Environment,
    stack: ExitStack,
    *,
    cluster_name: str | None = None,
    namespace: str | None = None,
    route: str | None = None,
) -> list[Target]:
    selected = cluster_name or environment.keycloak.get("cluster")
    clusters = [c for c in environment.clusters if not selected or c.name == selected]
    if not clusters:
        raise AgError("Selected Keycloak cluster is not listed in the environment file.")
    targets: list[Target] = []
    failures = []
    for cluster in clusters:
        try:
            connection = stack.enter_context(connect_cluster(cluster))
            arguments = ["get", "routes", "-o", "json", "--request-timeout=30s"]
            arguments += ["-n", namespace] if namespace else ["--all-namespaces"]
            response: Any = json.loads(oc(arguments, connection.context, connection.kubeconfig))
            for item in response["items"]:
                meta, spec = item["metadata"], item.get("spec", {})
                name = meta["name"]
                labels = meta.get("labels", {})
                matches = (
                    name == route
                    if route
                    else (
                        "keycloak" in name.lower()
                        or "keycloak" in spec.get("to", {}).get("name", "").lower()
                        or labels.get("app.kubernetes.io/name") == "keycloak"
                    )
                )
                if not matches or not spec.get("tls") or not spec.get("host"):
                    continue
                url = base_url("https://" + spec["host"] + spec.get("path", ""))
                targets.append(Target(connection, meta["namespace"], name, url))
        except (AgError, ValueError, TypeError, KeyError) as error:
            # The errors contain only sanitized messages, never command/HTTP bodies.
            failures.append(f"{cluster.name}: {error}")
    if failures:
        raise AgError(
            "Cannot complete Keycloak discovery. "
            + "; ".join(failures)
            + " Fix cluster access or select a known hosting cluster with --cluster."
        )
    return targets
