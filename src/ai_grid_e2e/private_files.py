"""Private files, atomic metadata writes, locks and explicit local storage roots."""

import fcntl
import json
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any, TextIO

from ai_grid_e2e.errors import AgError, ConfigError


@contextmanager
def locked_file(path: Path) -> Iterator[TextIO]:
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.parent.stat().st_mode & 0o077:
            raise ConfigError("Lock directory needs mode 0700 or stricter.")
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    except OSError:
        raise ConfigError(
            "Cannot open private operation lock; check directory and permissions."
        ) from None
    with os.fdopen(descriptor, "r+") as lock:
        if os.fstat(lock.fileno()).st_mode & 0o077:
            raise ConfigError("Lock file needs mode 0600 or stricter.")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
        except OSError:
            raise ConfigError("Cannot acquire private operation lock.") from None
        yield lock


def private_directory(path: Path) -> None:
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = path.lstat()
    except OSError:
        raise AgError("Cannot access private directory.") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise AgError("Private directories must be owned by you with mode 0700.")


def read_private(path: Path) -> dict[str, Any]:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor) as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise AgError("Private metadata must be owned by you with mode 0600.")
            result = json.load(stream)
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (OSError, ValueError):
        raise AgError("Cannot read private metadata.") from None


def write_private(path: Path, value: dict[str, Any]) -> None:
    private_directory(path.parent)
    temporary = path.with_suffix("." + os.urandom(8).hex() + ".tmp")
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            json.dump(value, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except OSError:
        raise AgError("Cannot save private metadata.") from None
    finally:
        with suppress(OSError):
            temporary.unlink(missing_ok=True)


def private_file(path: Path) -> int:
    """Reserve output before issuing a non-repeatable key creation request."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.parent.stat().st_mode & 0o077:
            raise AgError("Key output directory needs mode 0700 or stricter.")
        return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        raise AgError(
            f"Private output already exists: {path}. "
            "Choose a new --secret-file; the existing file was not changed."
        ) from None
    except OSError:
        raise AgError(
            "Cannot reserve private key output; use a new file in a private directory."
        ) from None


def state_root() -> Path:
    """Explicit roots are stable across working directories; preserve legacy default."""
    return Path(os.environ.get("AG_STATE_DIR", ".state")).expanduser().resolve()


def secrets_root() -> Path:
    return Path(os.environ.get("AG_SECRETS_DIR", ".secrets")).expanduser().resolve()
