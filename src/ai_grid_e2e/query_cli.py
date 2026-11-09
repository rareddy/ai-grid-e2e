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


def query_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    config = query_settings(args)
    try:
        if args.api_key_file:
            if (
                args.api_key_file.is_symlink()
                or not args.api_key_file.is_file()
                or args.api_key_file.stat().st_mode & 0o077
            ):
                raise AgError("API-key file must be a private regular file (mode 0600).")
            key = args.api_key_file.read_text().strip()
        else:
            key = os.environ.get(args.api_key_env, "").strip()
        body = json.loads(args.request_file.read_text())
    except (OSError, ValueError):
        raise AgError("Cannot read API-key reference or valid request JSON.") from None
    if not key or any(c.isspace() for c in key):
        raise AgError("API key is empty or contains whitespace.")
    body = build_chat_request(args.name, body, stream=args.stream)
    url = endpoint_url(config["url"], args.endpoint or config["url"])
    verify = tls_context(config.get("ca_file"), insecure=args.insecure, label="trusted tenant")
    event("inference_tls", verify_certificates=not args.insecure)
    if args.insecure:
        print("Warning: HTTPS certificate verification disabled for inference.", file=sys.stderr)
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
