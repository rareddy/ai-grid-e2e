"""Shared HTTPS policy for utility-owned HTTP clients."""

import ssl
from typing import TYPE_CHECKING

import httpx

from ai_grid_e2e.errors import ConfigError
from ai_grid_e2e.network import NetworkPolicy

if TYPE_CHECKING:
    from ai_grid_e2e.environment import Cluster, Environment


def tls_context(
    ca_file: str | None = None, *, insecure: bool = False, label: str = "trusted"
) -> ssl.SSLContext | bool:
    if insecure:
        return False
    try:
        return ssl.create_default_context(cafile=ca_file)
    except (OSError, ssl.SSLError):
        raise ConfigError(f"Cannot load {label} CA certificates.") from None


def http_client(
    *,
    verify: ssl.SSLContext | bool,
    base_url: str = "",
    timeout: float = 30,
    headers: dict[str, str] | None = None,
    network: dict[str, object] | None = None,
) -> httpx.Client:
    """Never follow credential redirects or implicitly use process proxy settings."""
    policy = NetworkPolicy.resolve(network)
    return httpx.Client(
        base_url=base_url,
        verify=verify,
        timeout=timeout,
        headers=headers,
        follow_redirects=False,
        trust_env=False,
        proxy=policy.proxy if "*" not in policy.bypass else None,
        mounts=policy.mounts() if policy.proxy and "*" not in policy.bypass else None,
    )


def cluster_for_context(environment: "Environment | None", context: str) -> "Cluster | None":
    matches = [c for c in environment.clusters if c.context == context] if environment else []
    if len(matches) > 1:
        raise ConfigError("Context matches multiple environment clusters.", field="clusters")
    return matches[0] if matches else None
