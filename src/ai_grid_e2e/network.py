"""Explicit network policy; proxy credentials are resolved only from references."""

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

from ai_grid_e2e.errors import ConfigError


@dataclass(frozen=True)
class NetworkPolicy:
    proxy: str | None = field(default=None, repr=False)
    bypass: tuple[str, ...] = ()

    @classmethod
    def resolve(cls, config: dict[str, Any] | None = None) -> "NetworkPolicy":
        config = {} if config is None else config
        if not isinstance(config, dict) or set(config) - {"proxy", "proxy-env", "no-proxy"}:
            raise ConfigError("network supports proxy, proxy-env and no-proxy only.")
        if "proxy" in config and "proxy-env" in config:
            raise ConfigError("Select network.proxy or network.proxy-env, not both.")
        proxy = config.get("proxy")
        if "proxy-env" in config:
            reference = config["proxy-env"]
            if not isinstance(reference, str) or not re.fullmatch(
                r"[A-Za-z_][A-Za-z0-9_]*", reference
            ):
                raise ConfigError("network.proxy-env must name an environment variable.")
            proxy = os.environ.get(reference)
            if not proxy:
                raise ConfigError("Set the configured network.proxy-env variable.")
        if proxy is not None:
            try:
                parsed = urlsplit(proxy)
                valid = (
                    parsed.scheme in ("http", "https")
                    and parsed.hostname
                    and parsed.path in ("", "/")
                    and not parsed.query
                    and not parsed.fragment
                    and not any(c.isspace() or ord(c) < 32 for c in proxy)
                )
                valid = valid and (parsed.port is None or parsed.port > 0)
                if "proxy-env" not in config and (parsed.username or parsed.password):
                    valid = False
            except (TypeError, ValueError, AttributeError):
                valid = False
            if not valid:
                raise ConfigError("Invalid proxy URL; use proxy-env for proxy credentials.")
        bypass = config.get("no-proxy", [])
        if isinstance(bypass, str):
            bypass = [item.strip() for item in bypass.split(",") if item.strip()]
        if not isinstance(bypass, list) or any(
            not isinstance(host, str) or not re.fullmatch(r"\.?[A-Za-z0-9][A-Za-z0-9.-]*|\*", host)
            for host in bypass
        ):
            raise ConfigError("network.no-proxy needs hostnames, .domain suffixes or *.")
        return cls(proxy, tuple(bypass))

    def mounts(self) -> dict[str, None]:
        return {
            "all://" + ("*" + host[1:] if host.startswith(".") else host): None
            for host in self.bypass
        }

    def browser_proxy(self) -> dict[str, str] | None:
        if "*" in self.bypass:
            return {"server": "direct://"}
        if not self.proxy:
            return None
        parsed = urlsplit(self.proxy)
        result = {
            "server": urlunsplit((parsed.scheme, parsed.netloc.rsplit("@", 1)[-1], "", "", ""))
        }
        if parsed.username is not None:
            result["username"] = unquote(parsed.username)
        if parsed.password is not None:
            result["password"] = unquote(parsed.password)
        if self.bypass:
            result["bypass"] = ",".join(self.bypass)
        return result

    def binding(self) -> str:
        if not self.proxy and "*" not in self.bypass:
            return "direct"
        return hashlib.sha256(json.dumps([self.proxy, self.bypass]).encode()).hexdigest()
