"""Private local browser workers shared across CLI processes.

A named session owns a Chromium context and an identity binding. Clients lease it
through a mode-0600 Unix socket; no CDP port, cookies or browser tokens are exposed.
Resource requests are serialized and the subject is verified before each request.
"""

import fcntl
import hashlib
import json
import os
import re
import socket
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import unquote, urlsplit

from ai_grid_e2e import browser_login
from ai_grid_e2e.audit import event
from ai_grid_e2e.browser_login import browser_credentials
from ai_grid_e2e.cluster_discovery import base_url
from ai_grid_e2e.errors import AgError, AuthenticationRequired
from ai_grid_e2e.network import NetworkPolicy
from ai_grid_e2e.private_files import private_directory as private_directory
from ai_grid_e2e.private_files import read_private as read_private
from ai_grid_e2e.private_files import state_root
from ai_grid_e2e.private_files import write_private as write_private
from ai_grid_e2e.tenant import (
    PORTAL_MODELS_PATH,
    PORTAL_PERSES_PREFIX,
    PORTAL_USAGE_QUERY,
    TenantAPI,
    TenantAuthenticationError,
)

MAX_MESSAGE = 8 * 1024 * 1024


class MessageStream(Protocol):
    def readline(self, size: int = -1) -> bytes: ...
    def write(self, data: bytes) -> int | None: ...
    def flush(self) -> None: ...


def receive(stream: MessageStream) -> dict[str, Any]:
    data = stream.readline(MAX_MESSAGE + 1)
    if not data or len(data) > MAX_MESSAGE or not data.endswith(b"\n"):
        raise AgError("Browser worker connection ended or exceeded its message limit.")
    try:
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError
        return result
    except ValueError:
        raise AgError("Invalid browser worker response; details omitted.") from None


def send(stream: MessageStream, value: dict[str, Any]) -> None:
    data = json.dumps(value).encode() + b"\n"
    if len(data) > MAX_MESSAGE:
        raise AgError("Browser worker message exceeds its size limit.")
    stream.write(data)
    stream.flush()


@dataclass(frozen=True)
class SessionSpec:
    root: Path
    scope: str
    origin: str
    name: str
    insecure: bool
    ca_file: str | None
    network_id: str = "direct"

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> "SessionSpec":
        origin = base_url(config["url"])
        if urlsplit(origin).path:
            raise AgError("Managed browser session URL must be an HTTPS origin.")
        name = config.get("session") or "default"
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name):
            raise AgError(
                "Session name must use 1-128 letters, digits, dots, dashes or underscores."
            )
        scope = json.dumps(["tenant", config.get("environment_scope", str(Path.cwd())), origin])
        root = (
            Path(os.environ.get("AG_BROWSER_SESSION_DIR", str(state_root() / "browser-sessions")))
            .expanduser()
            .resolve()
        )
        return cls(
            root,
            scope,
            origin,
            name,
            bool(config.get("insecure")),
            config.get("ca_file"),
            NetworkPolicy.resolve(config.get("network")).binding(),
        )

    @property
    def identity(self) -> str:
        return hashlib.sha256(
            json.dumps([str(self.root), self.scope, self.name]).encode()
        ).hexdigest()[:32]

    @property
    def metadata(self) -> Path:
        return self.root / (self.identity + ".json")

    @property
    def socket_path(self) -> Path:
        # Keep AF_UNIX paths below Linux's 108-byte limit regardless of checkout length.
        return (
            Path(tempfile.gettempdir())
            / ("ag-browser-" + str(os.getuid()))
            / (self.identity + ".sock")
        )

    def initial(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "url": self.origin,
            "session": self.name,
            "insecure": self.insecure,
            "ca_file": self.ca_file,
            "adapter": "tenant",
            "network_id": self.network_id,
        }


def _connect(spec: SessionSpec) -> socket.socket:
    info = spec.socket_path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise AgError("Browser worker socket must be owned by you with mode 0600.")
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    connection.settimeout(2)
    try:
        connection.connect(str(spec.socket_path))
        return connection
    except OSError:
        connection.close()
        raise


def open_worker(spec: SessionSpec, *, start: bool, secret_env: str | None = None) -> socket.socket:
    try:
        return _open_worker(spec, start=start, secret_env=secret_env)
    except OSError:
        raise AgError(
            "Cannot start browser worker; check local socket and session directory permissions."
        ) from None


def not_signed_in(name: str) -> AuthenticationRequired:
    """Tenant resource commands reuse a session; only ``ag login`` signs in."""
    return AuthenticationRequired(
        f'Session "{name}" is not signed in; tenant commands use a session signed in with ag login.'
    )


def _open_worker(spec: SessionSpec, *, start: bool, secret_env: str | None) -> socket.socket:
    if not start:
        try:
            return _connect(spec)
        except OSError:
            raise not_signed_in(spec.name) from None
    private_directory(spec.root)
    private_directory(spec.socket_path.parent)
    lock_path = spec.root / (spec.identity + ".start.lock")
    descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            return _connect(spec)
        except OSError:
            pass
        if spec.metadata.exists():
            existing = read_private(spec.metadata)
            if any(
                existing.get(key) != spec.initial()[key]
                for key in ("scope", "url", "session", "adapter")
            ):
                raise AgError(
                    "Session settings differ from its saved binding. Use another --session name "
                    "or restore the original environment."
                )
            existing.update(spec.initial())
            write_private(spec.metadata, existing)
        else:
            write_private(spec.metadata, spec.initial())
        # No resource credentials are passed to the browser worker.
        environment = {
            key: value
            for key, value in os.environ.items()
            if not re.search(r"TOKEN|PASSWORD|SECRET|CREDENTIAL|API_KEY|KUBECONFIG", key, re.I)
            and key != secret_env
            and key not in ("DEBUG", "PWDEBUG")
        }
        process = subprocess.Popen(
            [sys.executable, "-m", "ai_grid_e2e.browser_sessions", "--serve", str(spec.metadata)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
            env=environment,
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                return _connect(spec)
            except OSError:
                if process.poll() is not None:
                    break
                time.sleep(0.05)  # Bounded local socket readiness polling, not a product wait.
        raise AgError(
            "Browser worker could not start; check the Python environment and session directory."
        )


@dataclass
class BrowserResponse:
    status: int
    body: Any
    valid_json: bool = True
    headers: dict[str, str] = field(default_factory=dict)

    def json(self) -> Any:
        if not self.valid_json:
            raise ValueError("Response was not JSON; body omitted.")
        return self.body


# The worker ends a client's lease after 35 seconds without a request (serve()).
LEASE_RENEW_SECONDS = 25


class BrowserSession:
    def __init__(self, connection: socket.socket) -> None:
        self.connection = connection
        self.stream = connection.makefile("rwb")
        self.last_used = time.monotonic()
        # Set by managed_browser_session: reconnects and re-verifies the same session.
        self.renew: Callable[[], None] | None = None

    def call(self, operation: str, **arguments: Any) -> dict[str, Any]:
        # A command can wait longer than the worker's lease (for example at an apply
        # question). Renew before sending, so no request goes to a closed connection.
        if (
            operation != "acquire"
            and self.renew is not None
            and time.monotonic() - self.last_used > LEASE_RENEW_SECONDS
        ):
            self.renew()
        self.last_used = time.monotonic()
        try:
            send(self.stream, {"operation": operation, **arguments})
            result = receive(self.stream)
        except (OSError, ValueError):
            raise AgError(
                "Browser worker connection failed. An operation may have completed; "
                "inspect state before retrying."
            ) from None
        if not result.get("ok"):
            error = TenantAuthenticationError if result.get("auth_required") else AgError
            raise error(result.get("error", "Browser session operation failed; details omitted."))
        return result

    def fetch(
        self,
        url: str,
        *,
        method: str,
        max_redirects: int = 0,
        timeout: int = 30000,
        data: Any = None,
    ) -> BrowserResponse:
        if max_redirects != 0:
            raise AgError("Managed browser API requests must not follow redirects.")
        try:
            result = self.call(
                "fetch", url=url, method=method, data=data, timeout=min(timeout, 30000)
            )
        except AgError as exc:
            # A running worker retains the endpoint guard from when it was launched.
            if (url.endswith(PORTAL_MODELS_PATH) or "/perses/api/proxy/" in url) and str(
                exc
            ) == "Browser request is outside the selected session's tenant API.":
                raise AgError(
                    "Browser worker predates this endpoint; "
                    "the session must be signed in again to load the updated worker."
                ) from None
            raise
        return BrowserResponse(
            result["status"],
            result.get("body"),
            result.get("valid_json", True),
            result.get("headers", {}),
        )

    def close(self) -> None:
        # The worker may already have ended this connection; closing must not replace
        # the error that is being reported.
        try:
            self.stream.close()
        except OSError:
            pass
        finally:
            self.connection.close()


@contextmanager
def managed_browser_session(
    config: Mapping[str, Any], *, interactive: bool, sign_in: bool = True
) -> Iterator[BrowserSession]:
    """Lease the named session. Without ``sign_in`` it must already be signed in."""
    spec = SessionSpec.from_config(config)
    credentials = browser_credentials(config, require_password=False) if sign_in else None
    interactive = interactive and sign_in
    automatic = credentials is not None
    connection = open_worker(
        spec,
        start=sign_in and (interactive or automatic),
        secret_env=config.get("password_env"),
    )
    connection.settimeout(config.get("login_timeout", 300) + 60)
    session = BrowserSession(connection)
    event("browser_session_acquire", session=spec.name, tenant_url=spec.origin)
    if interactive:
        print(f"Checking browser session {spec.name}; sign in if prompted.", file=sys.stderr)
        if spec.ca_file and not spec.insecure:
            print(
                "For browser SSO, also trust the tenant/Keycloak CA in Chromium.", file=sys.stderr
            )
    try:
        try:
            result = session.call(
                "acquire",
                scope=spec.scope,
                session=spec.name,
                url=spec.origin,
                interactive=interactive,
                insecure=spec.insecure,
                ca_file=spec.ca_file,
                login_timeout=config.get("login_timeout", 300),
                credentials=credentials,
                browser=config.get("browser", "chrome" if credentials else "chromium"),
                headless=credentials is not None and not config.get("headed", False),
                network_id=spec.network_id,
                proxy=NetworkPolicy.resolve(config.get("network")).browser_proxy(),
            )
        except Exception as error:
            discard_unverified(session, spec)
            if not sign_in and isinstance(error, TenantAuthenticationError):
                raise not_signed_in(spec.name) from None
            raise
        finally:
            if credentials:
                credentials.clear()
        if (automatic or spec.network_id != "direct") and result.get("protocol") != 3:
            raise AgError(
                "Browser worker predates automatic login/network support; "
                "the session must be signed in again."
            )
        event(
            "browser_session_verified",
            session=spec.name,
            user_subject=result["subject"],
            reused=result["reused"],
        )
        subject = result["subject"]

        def renew() -> None:
            session.close()
            fresh = open_worker(spec, start=False)
            fresh.settimeout(config.get("login_timeout", 300) + 60)
            session.connection, session.stream = fresh, fresh.makefile("rwb")
            renewed = session.call(
                "acquire",
                scope=spec.scope,
                session=spec.name,
                url=spec.origin,
                interactive=False,
                insecure=spec.insecure,
                ca_file=spec.ca_file,
                login_timeout=config.get("login_timeout", 300),
                credentials=None,
                browser=config.get("browser", "chrome" if automatic else "chromium"),
                headless=not config.get("headed", False),
                network_id=spec.network_id,
                proxy=NetworkPolicy.resolve(config.get("network")).browser_proxy(),
            )
            if renewed.get("subject") != subject:
                raise AgError("Browser session identity changed; sign in again.")
            event("browser_session_renewed", session=spec.name)

        session.renew = renew
        yield session
    finally:
        session.close()  # Release this lease; the worker keeps the browser alive.


def discard_unverified(session: BrowserSession, spec: SessionSpec) -> None:
    """Stop a worker left without a signed-in user, so a failed login leaves no browser.

    A signed-in session that refused this request (for example other TLS settings)
    keeps running for the commands that already use it.
    """
    session.connection.settimeout(35)
    try:
        if session.call("status")["state"] != "authenticated":
            session.call("stop")
            event("browser_session_discarded", session=spec.name)
    except (AgError, OSError):
        pass  # Best effort; the original error is what the user needs.


def replace_changed_session(config: Mapping[str, Any]) -> bool:
    """Log out a running session whose TLS or network settings differ from ``config``.

    Only ``ag login`` replaces a session this way; other commands refuse the mismatch.
    Returns whether a running session was logged out. The saved binding (environment,
    URL, name) still has to match.
    """
    spec = SessionSpec.from_config(config)
    if not spec.metadata.exists():
        return False
    record = read_private(spec.metadata)
    current = spec.initial()
    if all(
        record.get(key, default) == current[key]
        for key, default in (("insecure", False), ("ca_file", None), ("network_id", "direct"))
    ):
        return False
    stopped = any(item.get("stopped") for item in session_inventory(config, stop=True))
    if stopped:
        event("browser_session_replaced", session=spec.name)
    return stopped


class BrowserOwner:
    """Worker-only browser lifetime and identity guard, with no command-specific operations."""

    def __init__(self, metadata: Path) -> None:
        self.metadata = metadata
        self.config = read_private(metadata)
        self.runtime_manager: Any = None
        self.runtime: Any = None
        self.browser: Any = None
        self.context: Any = None
        self.page: Any = None
        self.api: TenantAPI | None = None
        self.proxy: dict[str, str] | None = None

    def bind(self, identity: dict[str, Any]) -> None:
        subject = identity.get("sub")
        if not isinstance(subject, str) or not subject.strip():
            raise AgError("Browser session did not verify an end-user identity.")
        saved = self.config.get("subject")
        if saved and saved != subject:
            self.close()
            raise AgError(
                "Signed-in user differs from this session's identity binding. "
                "Use a different --session name."
            )
        self.config["subject"] = subject
        self.config["last_verified"] = datetime.now(UTC).isoformat()
        write_private(self.metadata, self.config)

    def verify(self) -> None:
        if self.api is None:
            raise TenantAuthenticationError("Browser session needs sign-in.")
        if self.page.is_closed() or not self.browser.is_connected():
            self.close()
            raise TenantAuthenticationError("Browser window is closed; sign in again.")
        identity = self.api.authenticate()
        if self.page.is_closed() or not self.browser.is_connected():
            self.close()
            raise TenantAuthenticationError("Browser window is closed; sign in again.")
        self.bind(identity)

    def launch(self) -> None:
        playwright = browser_login.load_playwright()
        try:
            self.runtime_manager = playwright.sync_playwright()
            self.runtime = self.runtime_manager.start()
            login = browser_login.launch_browser(
                self.runtime,
                self.config["url"],
                headless=self.config.get("headless", False),
                channel=self.config.get("browser", "chromium"),
                insecure=self.config["insecure"],
                proxy=self.proxy,
            )
            self.browser, self.context, self.page, self.api = (
                login.browser,
                login.context,
                login.page,
                login.api,
            )
        except Exception:
            self.close()
            raise

    def acquire(self, request: dict[str, Any]) -> dict[str, Any]:
        if request.get("network_id", "direct") != self.config.get("network_id", "direct"):
            raise AgError(
                "Browser session network settings differ; logout or choose another session."
            )
        self.proxy = request.get("proxy")
        if any(request.get(key) != self.config[key] for key in ("scope", "session", "url")):
            raise AgError("Browser session does not match the selected environment and identity.")
        if request.get("insecure", False) != self.config["insecure"] or request.get(
            "ca_file"
        ) != self.config.get("ca_file"):
            raise AgError(
                "Browser session TLS settings differ; log out of it or use another session name."
            )
        credentials = request.get("credentials")
        selector = None
        if credentials:
            from ai_grid_e2e.browser_login import login_origin

            if (
                not isinstance(credentials, dict)
                or any(
                    not isinstance(credentials.get(key), str) or not credentials[key]
                    for key in ("username", "origin")
                )
                or not isinstance(credentials.get("password"), str)
            ):
                raise AgError("Invalid automatic login inputs; details omitted.")
            selector = [
                credentials["username"],
                login_origin(credentials["origin"]),
                credentials.get("idp", ""),
            ]
            saved = self.config.get("login_selector")
            if saved and selector != saved:
                raise AgError(
                    "This session is bound to another login identity; select another --session."
                )
            if not saved:
                if not credentials["password"]:
                    raise AgError("Set the referenced end-user password environment variable.")
                # An unbound username cannot borrow an existing manual user's cookies.
                self.close()
        if self.context is not None:
            try:
                self.verify()
                return {"subject": self.config["subject"], "reused": True}
            except TenantAuthenticationError:
                pass
            except AgError:
                if self.browser is None or self.browser.is_connected():
                    raise
                self.close()
        if not request.get("interactive") and not credentials:
            raise TenantAuthenticationError("Browser session expired or closed.")
        if credentials:
            if not credentials["password"]:
                raise AgError("Set the referenced end-user password environment variable.")
            self.close()  # Reauthenticate from a fresh cookie jar after expiry.
        if self.context is None:
            self.config["browser"] = request.get("browser", "chrome" if credentials else "chromium")
            self.config["headless"] = request.get("headless", bool(credentials))
            self.launch()
        if self.api is None:
            raise AgError("Browser session has no tenant connection.")
        try:
            browser_login.sign_in(
                self.page,
                self.api,
                credentials=credentials,
                timeout=request.get("login_timeout", 300),
            )
            self.bind(self.api.identity)
            if selector:
                self.config["login_selector"] = selector
                write_private(self.metadata, self.config)
        except Exception:
            if credentials:
                self.close()
            raise
        return {"subject": self.config["subject"], "reused": False}

    def fetch(self, request: dict[str, Any]) -> dict[str, Any]:
        if self.context is None:
            raise TenantAuthenticationError("Browser session is closed; sign in again.")
        url = request.get("url", "")
        target, origin = urlsplit(url), urlsplit(self.config["url"])
        decoded_path = unquote(target.path)
        method = request.get("method", "GET")
        model_discovery = target.path + "?" + target.query == PORTAL_MODELS_PATH and method == "GET"
        # Usage logs: Loki reads through the portal's Perses proxy, GET only.
        usage_read = (
            method == "GET"
            and target.path.startswith(PORTAL_PERSES_PREFIX + "/")
            and PORTAL_USAGE_QUERY.fullmatch(target.path[len(PORTAL_PERSES_PREFIX) :]) is not None
        )
        if (
            target.scheme != origin.scheme
            or target.hostname != origin.hostname
            or (target.port or 443) != (origin.port or 443)
            or target.username
            or target.password
            or not (
                target.path.startswith("/maas-portal/maas/api/v1/") or model_discovery or usage_read
            )
            or "\\" in decoded_path
            or any(part in (".", "..") for part in decoded_path.split("/"))
            or target.fragment
        ):
            raise AgError("Browser request is outside the selected session's tenant API.")
        if method not in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"):
            raise AgError("Unsupported managed browser request method.")
        self.verify()  # A manual user switch cannot silently redirect a later command's writes.
        response = self.context.request.fetch(
            url,
            method=method,
            data=request.get("data"),
            max_redirects=0,
            timeout=min(request.get("timeout", 30000), 30000),
        )
        try:
            try:
                body, valid = response.json(), True
            except Exception:
                body, valid = None, False
            from ai_grid_e2e.responses import safe_headers

            return {
                "status": response.status,
                "body": body,
                "valid_json": valid,
                "headers": safe_headers(response.headers),
            }
        finally:
            response.dispose()

    def status(self) -> str:
        if self.context is None:
            return "closed"
        try:
            self.verify()
            return "authenticated"
        except TenantAuthenticationError:
            return "expired"
        except AgError:
            return "unavailable"

    def close(self) -> None:
        for resource in (self.context, self.browser):
            if resource is not None:
                try:
                    resource.close()
                except Exception:
                    pass
        if self.runtime is not None:
            try:
                self.runtime.stop()
            except Exception:
                pass
        self.runtime_manager = self.runtime = self.browser = self.context = self.page = self.api = (
            None
        )


def serve(metadata: Path) -> None:
    owner = BrowserOwner(metadata)
    config = owner.config
    scope_id = metadata.stem
    socket_path = (
        Path(tempfile.gettempdir()) / ("ag-browser-" + str(os.getuid())) / (scope_id + ".sock")
    )
    private_directory(socket_path.parent)
    descriptor = os.open(
        metadata.with_suffix(".worker.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "w") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        socket_path.unlink(missing_ok=True)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(str(socket_path))
            os.chmod(socket_path, 0o600)
            server.listen(8)
            server.settimeout(1800)  # Close forgotten browsers after 30 minutes without a command.
            started = last_used = time.monotonic()
            stopping = False
            while not stopping:
                try:
                    connection, _ = server.accept()
                except TimeoutError:
                    break
                connection.settimeout(35)  # Bound a stalled client's idle lease/read window.
                leased = False
                with connection, connection.makefile("rwb") as stream:
                    while True:
                        try:
                            request = receive(stream)
                        except (AgError, OSError):
                            break
                        try:
                            operation = request.get("operation")
                            if operation == "acquire":
                                result = owner.acquire(request)
                                leased = True
                            elif operation == "fetch" and leased:
                                result = owner.fetch(request)
                            elif operation == "status":
                                result = {
                                    "state": owner.status(),
                                    "subject": config.get("subject"),
                                    "age_seconds": int(time.monotonic() - started),
                                    "idle_seconds": int(time.monotonic() - last_used),
                                }
                            elif operation == "stop":
                                owner.close()
                                stopping, result = True, {"state": "closed"}
                            else:
                                raise AgError(
                                    "Browser worker operation requires a verified session lease."
                                )
                            if operation != "status":
                                last_used = time.monotonic()
                            response = {"ok": True, "protocol": 3, **result}
                        except AgError as error:
                            response = {
                                "ok": False,
                                "error": str(error),
                                "auth_required": isinstance(error, TenantAuthenticationError),
                            }
                        except Exception:
                            response = {
                                "ok": False,
                                "error": "Browser operation failed; details omitted. A request may "
                                "have completed; inspect state before retrying.",
                            }
                        finally:
                            credentials = request.pop("credentials", None)
                            if isinstance(credentials, dict):
                                credentials.clear()
                        try:
                            send(stream, response)
                        except (OSError, AgError):
                            break
                        if stopping:
                            break
        finally:
            owner.close()
            server.close()
            socket_path.unlink(missing_ok=True)


def session_inventory(
    config: Mapping[str, Any], *, stop: bool = False, all_sessions: bool = False
) -> list[dict[str, Any]]:
    spec = SessionSpec.from_config(config)
    if not spec.root.exists():
        return []
    private_directory(spec.root)
    results = []
    for path in sorted(spec.root.glob("*.json")):
        record = read_private(path)
        if record.get("scope") != spec.scope:
            continue
        if not all_sessions and record.get("session") != spec.name:
            continue
        selected = SessionSpec(
            spec.root,
            spec.scope,
            spec.origin,
            record["session"],
            record["insecure"],
            record.get("ca_file"),
        )
        state = "closed"
        ages: dict[str, Any] = {}
        stopped = False
        try:
            connection = _connect(selected)
        except OSError:
            pass
        else:
            stopped = stop
            connection.settimeout(35 if stop else 5)
            client = BrowserSession(connection)
            try:
                try:
                    result = client.call("stop" if stop else "status")
                    state = result["state"]
                    ages = {
                        key: result[key] for key in ("age_seconds", "idle_seconds") if key in result
                    }
                except AgError:
                    if stop:
                        raise AgError(
                            "Could not confirm browser logout; session may be busy. Retry logout."
                        ) from None
                    state = "busy-or-unavailable"
            finally:
                client.close()
            if stop:
                deadline = time.monotonic() + 5
                while selected.socket_path.exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                if selected.socket_path.exists():
                    raise AgError("Browser worker has not finished closing; retry logout.")
        results.append(
            {
                "session": record["session"],
                "subject": record.get("subject"),
                "state": state,
                **({"stopped": True} if stopped else {}),
                "tls_verification": not record["insecure"],
                "last_verified": record.get("last_verified"),
                **ages,
            }
        )
    return results


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        serve(Path(sys.argv[2]))
