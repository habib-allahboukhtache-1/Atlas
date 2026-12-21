"""Handler registry: job type -> handler, filled by the pipeline modules.

The worker process (``atlas worker``) does not import every pipeline
module itself; modules register their handlers here at import time,
and the CLI imports the package that owns the job types it was asked
to run. Tests register their own handlers and restore the registry.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atlas.jobs.worker import Handler

__all__ = ["available_handlers", "get_handler", "register_handler", "reset_registry"]

_HANDLERS: dict[str, Handler] = {}


def register_handler(name: str, handler: Handler) -> None:
    """Register (or replace) the handler for a job type."""
    if not name or name != name.strip().lower():
        raise ValueError(f"job type must be lowercase without whitespace, got {name!r}")
    if not callable(handler):
        raise ValueError(f"handler for {name!r} is not callable")
    _HANDLERS[name] = handler


def get_handler(name: str) -> Handler:
    """Look up a handler; unknown names raise with the available types."""
    try:
        return _HANDLERS[name]
    except KeyError:
        known = ", ".join(sorted(_HANDLERS)) or "(none)"
        raise ValueError(f"unknown job type {name!r}; registered: {known}") from None


def available_handlers() -> dict[str, Handler]:
    """All registered handlers (a copy - callers must not mutate)."""
    return dict(_HANDLERS)


def reset_registry() -> None:
    """Drop every registration (tests only)."""
    _HANDLERS.clear()
