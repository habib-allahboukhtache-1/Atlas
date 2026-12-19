"""The ATLAS HTTP API (Phase 6, ADR 014).

Public surface: :func:`create_app`. Run with::

    uvicorn "atlas.api.app:create_app" --factory --port 8000
"""

from atlas.api.app import API_VERSION, create_app

__all__ = ["API_VERSION", "create_app"]
