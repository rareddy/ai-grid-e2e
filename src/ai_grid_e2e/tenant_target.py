"""Resolved tenant transport settings shared by access and browser adapters."""

from typing import Any, NotRequired, TypedDict


class TenantTarget(TypedDict):
    """Resolved connection mapping consumed by the shared session transport."""

    url: str
    environment_scope: str
    session: str
    ephemeral: bool
    headed: bool
    insecure: bool
    login_timeout: int
    ca_file: NotRequired[str]
    username: NotRequired[str]
    password_env: NotRequired[str | None]
    login_origin: NotRequired[str]
    login_idp: NotRequired[str | None]
    browser: NotRequired[str]
    user_token_env: NotRequired[str]
    discovery_context: NotRequired[str]
    protections: NotRequired[dict[str, tuple[str, ...]]]
    password_input: NotRequired[Any]
    manual_login: NotRequired[bool]
    network: NotRequired[dict[str, Any]]
