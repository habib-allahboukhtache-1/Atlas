"""Analytics wiring for the API (Phase 9, ADR 025).

Salt resolution is the one piece with real policy in it: the query
hash is only non-reversible if the salt is secret and stable. The
configured salt wins; otherwise a random one is generated ONCE and
kept under the (git-ignored) data directory - never in git, never
in logs.
"""

from __future__ import annotations

import os
import secrets
import tempfile
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from atlas.api.services import Services

__all__ = ["analytics_salt"]


def analytics_salt(services: Services) -> str:
    """The deployment's query-hash salt (cached on the services object)."""
    if services.analytics_salt:
        return services.analytics_salt
    configured = services.settings.analytics.hash_salt
    if configured:
        salt = configured
    else:
        salt = _load_or_create_salt(services.settings.storage.data_dir / ".analytics-salt")
    services.analytics_salt = salt
    return salt


def _load_or_create_salt(path: Path) -> str:
    if path.exists():
        existing = path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    path.parent.mkdir(parents=True, exist_ok=True)
    salt = secrets.token_hex(16)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".salt-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(salt)
        os.replace(tmp_name, path)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
    return salt
