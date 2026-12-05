"""Browser-free inference through the configured gateway with API-key auth only."""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.command_context import invocation
from ai_grid_e2e.configuration import (
    add_common_arguments,
    gateway_settings,
    resolve_gateway,
    section_settings,
)
from ai_grid_e2e.connections import http_client, tls_context
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.inference import build_chat_request, chat, endpoint_url


def query_arguments(command: argparse.ArgumentParser) -> None:
    command.set_defaults(kind="inference")
    command.add_argument("name", help="Exact model ID")
    add_common_arguments(
        command,
        "environment",
        "environment_context",
        "tenant_url",
        "tenant_ca_file",
        "insecure",
        "interactive",
    )
    keys = command.add_mutually_exclusive_group(required=True)
    keys.add_argument("--api-key-file", type=Path)
    keys.add_argument("--api-key-env")
    command.add_argument("--endpoint", help="Model base URL at the configured gateway")
    command.add_argument("--request-file", type=Path, required=True, help="OpenAI chat JSON body")
    command.add_argument("--stream", action="store_true")


def query_settings(args: argparse.Namespace) -> dict[str, Any]:
    """Read connection settings only; never resolve tenant credentials or sessions."""
    args = invocation(args)
    config = gateway_settings(args, section_settings(args, "tenant"))
    return {
        "url": resolve_gateway(args, config),
        "ca_file": config.get("ca_file"),
        "network": section_settings(args, "network"),
    }


def read_api_key(args: argparse.Namespace) -> str:
    """The key from its private file or environment variable; never echoed."""
    path: Path | None = args.api_key_file
    if path is None:
        key = os.environ.get(args.api_key_env, "")
        if not key:
            raise AgError(f"Set the API-key environment variable {args.api_key_env}.")
        return key.strip()
    if not path.exists():
        raise AgError(f"API-key file {path} not found.")
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise AgError(f"API-key file {path} must be a private regular file (mode 0600).")
    try:
        return path.read_text().strip()
    except (OSError, UnicodeError):
        raise AgError(f"Cannot read API-key file {path}.") from None


def read_request(path: Path) -> Any:
    """The OpenAI chat body; errors name the file and line, never its contents."""
    try:
        text = path.read_text()
    except FileNotFoundError:
        raise AgError(f"Request file {path} not found.") from None
    except (OSError, UnicodeError):
        raise AgError(f"Cannot read request file {path}.") from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise AgError(
            f"Request file {path} is not valid JSON (line {error.lineno}, column {error.colno})."
        ) from None


def query_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    config = query_settings(args)
    key = read_api_key(args)
    body = read_request(args.request_file)
    if not key or any(c.isspace() for c in key):
        raise AgError("API key is empty or contains whitespace.")
    body = build_chat_request(args.name, body, stream=args.stream)
    url = endpoint_url(config["url"], args.endpoint or config["url"])
    verify = tls_context(config.get("ca_file"), insecure=args.insecure, label="trusted tenant")
    event("inference_tls", verify_certificates=not args.insecure)
    with http_client(verify=verify, timeout=120, network=config.get("network")) as http:

        def record_response(response: Any) -> None:
            args.state.response_metadata = {
                "status_code": response.status_code,
                "headers": response.headers,
                "elapsed_seconds": response.elapsed_seconds,
            }
            if getattr(args, "verbose", 0):
                print(json.dumps(args.state.response_metadata), file=sys.stderr)

        for value in chat(http, url, key, body, evidence=record_response):
            print(json.dumps(value), flush=True)
