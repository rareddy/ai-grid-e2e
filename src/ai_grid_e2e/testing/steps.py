"""Sanitized scenario boundaries shared by live tests and fixtures."""

from collections.abc import Iterator
from contextlib import contextmanager

from ai_grid_e2e.audit import event
from ai_grid_e2e.errors import AgError


@contextmanager
def step(name: str) -> Iterator[None]:
    """Keep browser call logs, OAuth URLs and response bodies out of pytest failures."""
    __tracebackhide__ = True
    event("smoke_step", step=name, status="started")
    try:
        yield
    except Exception as error:
        event("smoke_step", step=name, status="failed", error_type=type(error).__name__)
        detail = str(error) if isinstance(error, AgError) else "Details omitted; inspect this step."
        raise AgError(f"{name}: {detail}") from None
    else:
        event("smoke_step", step=name, status="passed")
