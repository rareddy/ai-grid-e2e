"""Private, append-only JSON-lines audit of CLI invocations and operations."""

import fcntl
import json
import os
import re
import shlex
import stat
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit


class AuditError(Exception):
    """Audit failures must be visible before further mutations are attempted."""


active: ContextVar["Audit | None"] = ContextVar("ag_audit", default=None)


def sanitized(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: sanitized(item) for key, item in value.items()}
    if isinstance(value, list):
        return [sanitized(item) for item in value]
    if not isinstance(value, str):
        return value
    if value.lower().startswith(("https://", "http://", "hf://", "oci://", "s3://", "pvc://")):
        try:
            parsed = urlsplit(value)
            value = urlunsplit(
                (parsed.scheme, parsed.netloc.rsplit("@", 1)[-1], parsed.path, "", "")
            )
        except ValueError:
            value = "<INVALID_URL>"
    for name, secret in os.environ.items():
        if re.search(r"TOKEN|PASSWORD|SECRET|API_KEY|CREDENTIAL", name, re.I) and len(secret) >= 6:
            value = value.replace(secret, "<REDACTED>")
    return value


def safe_argv(argv: list[str]) -> list[str]:
    """Allow only supported non-secret options, including their reference values."""
    values = {
        "--filename",
        "-f",
        "--since",
        "--start",
        "--end",
        "--datasource",
        "--group-by",
        "--organization-id",
        "--user-id",
        "--usage-cluster",
        "--keycloak-url",
        "--issuer",
        "--broker-client-id",
        "--client-secret-name",
        "--idp-config-file",
        "--patch-file",
        "--type",
        "--confirm-cluster",
        "--api-key-file",
        "--api-key-env",
        "--request-file",
        "--endpoint",
        "--as",
        "--context",
        "--environment",
        "-e",
        "--environment-context",
        "--kubeconfig",
        "--cluster",
        "--namespace",
        "-n",
        "--route",
        "--deployment",
        "--url",
        "--ca-file",
        "--shared-realm",
        "--app-client",
        "--organization-alias",
        "--confirm-realm",
        "--confirm-user",
        "--confirm-group",
        "--confirm-subscription",
        "--confirm-organization",
        "--confirm-model",
        "--organization",
        "--provider-url",
        "--provider-context",
        "--provider-namespace",
        "--provider-route",
        "--provider-ca-file",
        "--provider-token-env",
        "--tenant-url",
        "--tenant-ca-file",
        "--login-timeout",
        "--session",
        "--username",
        "--login-origin",
        "--login-idp",
        "--browser",
        "--user-token-env",
        "--discovery-context",
        "--state-dir",
        "--subscription",
        "--expires-in",
        "--secret-file",
        "--confirm-api-key",
        "--uri",
        "--target-cluster",
        "--replicas",
        "--base-ref",
        "--runtime",
        "--image",
        "--request",
        "--limit",
        "--model",
        "--token-limit",
        "--window",
        "--priority",
        "--description",
        "--realm",
        "--email",
        "--first-name",
        "--last-name",
        "--group",
        "--role",
        "--password-env",
        "--display-name",
        "--idp-alias",
        "--domain",
        "--admin-secret",
        "--token-env",
        "--client-id",
        "--client-secret-env",
        "--admin-user-env",
        "--admin-password-env",
        "--auth-realm",
        "--output",
        "-o",
    }
    flags = {
        "--debug",
        "--verbose",
        "-v",
        "--summary",
        "--stream",
        "--trust-email",
        "--no-trust-email",
        "--insecure",
        "--ephemeral",
        "--headed",
        "--all",
        "--interactive",
        "-i",
        "--apply",
        "--dry-run",
        "--no-groups",
        "--unlimited",
        "--permanent-password",
        "--verify-test-email",
        "--allow-unmanaged",
        "--help",
        "-h",
    }
    result = ["ag"]
    positional = 0
    index = 0
    while index < len(argv):
        word = argv[index]
        option, separator, item = word.partition("=")
        if option in values:
            result.append(option)
            if separator:
                result.append(item)
            elif index + 1 < len(argv):
                index += 1
                result.append(argv[index])
        elif word in flags:
            result.append(word)
        elif not word.startswith("-") and positional < 3:
            pattern = r"[A-Za-z0-9_.-]{1,128}"
            if positional == 2 and result[1:3] in (
                ["create", "group"],
                ["remove", "group"],
                ["get", "group"],
                ["get", "groups"],
                ["list", "group"],
                ["list", "groups"],
                ["get", "models"],
                ["get", "model"],
                ["list", "models"],
                ["list", "model"],
            ):
                pattern = r"[A-Za-z0-9_.-]{1,128}(?:/[A-Za-z0-9_.-]{1,128})*"
            result.append(word if re.fullmatch(pattern, word) else "<REDACTED>")
            positional += 1
        else:
            # Unknown option names and values can contain accidentally supplied
            # credentials. Do not put either into the log.
            result.append("<REDACTED>")
            positional = 3
            if word.startswith("-") and not separator and index + 1 < len(argv):
                if not argv[index + 1].startswith("-"):
                    index += 1
        index += 1
    return list(sanitized(result))


class Audit:
    def __init__(self) -> None:
        self.command_id = uuid.uuid4().hex
        self.session_id = os.environ.get("AG_SESSION_ID") or self.command_id
        directory = Path(os.environ.get("AG_AUDIT_DIR", ".logs")).expanduser()
        self.path = directory / ("ag-" + datetime.now(UTC).strftime("%Y-%m-%d") + ".log")
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            # Do not follow a log-file symlink or append to a file readable by others.
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
            self.stream = os.fdopen(fd, "a", encoding="utf-8")
            if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_mode & 0o077:
                self.stream.close()
                raise OSError()
        except OSError:
            raise AuditError(
                "Cannot open private audit log; check AG_AUDIT_DIR and file permissions."
            ) from None

    def record(self, event: str, **fields: Any) -> None:
        entry = sanitized(
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "session_id": self.session_id,
                "command_id": self.command_id,
                "event": event,
                **fields,
            }
        )
        try:
            fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX)
            try:
                self.stream.write(json.dumps(entry, ensure_ascii=True) + "\n")
                self.stream.flush()
                os.fsync(self.stream.fileno())
            finally:
                fcntl.flock(self.stream.fileno(), fcntl.LOCK_UN)
        except OSError:
            raise AuditError(
                "Audit log write failed; stopping further work. "
                "An in-flight operation may have completed; inspect the target before retrying."
            ) from None

    def close(self) -> None:
        self.stream.close()


def event(name: str, **fields: Any) -> None:
    audit = active.get()
    if audit:
        audit.record(name, **fields)


def replay(argv: list[str], *, omit_confirmations: bool = False) -> dict[str, Any]:
    safe = safe_argv(argv)
    if omit_confirmations:
        result = []
        index = 0
        while index < len(safe):
            if safe[index].startswith("--confirm-"):
                index += 2
                continue
            result.append(safe[index])
            index += 1
        safe = result
    return {"replay_argv": safe, "replay_command": shlex.join(safe)}
