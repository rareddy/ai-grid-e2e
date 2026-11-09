"""Shared protection defaults and environment-specific additions for mutations."""

import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType

active: ContextVar[Mapping[str, tuple[str, ...]]] = ContextVar(
    "ag_protection", default=MappingProxyType({})
)


def is_protected(kind: str, name: str, *, extra: tuple[str, ...] = ()) -> bool:
    normalized = name.casefold().replace(" ", "-")
    defaults = {"local-cluster", "hub"} if kind == "cluster" else {"master", "main", "saas"}
    additions = (*active.get().get(kind + "s", ()), *extra)
    return (
        normalized in defaults
        or kind in ("realm", "organization")
        and bool(re.fullmatch(r"grid-tenant-\d+(?:-idp)?", normalized))
        or normalized in {value.casefold().replace(" ", "-") for value in additions}
    )


@contextmanager
def protection_scope(additions: Mapping[str, tuple[str, ...]]) -> Iterator[None]:
    token = active.set(MappingProxyType({key: tuple(values) for key, values in additions.items()}))
    try:
        yield
    finally:
        active.reset(token)
