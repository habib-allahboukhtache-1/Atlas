"""The ``/api/v1`` routes (ADR 014).

Routes are thin: they read ``request.app.state.services``, call into
the engine/query layers and shape typed responses. No retrieval or
storage logic lives here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter, Request

from atlas.api.schemas import FieldStatsResponse, IndexStatsResponse

if TYPE_CHECKING:
    from atlas.api.services import Services

__all__ = ["router"]

router = APIRouter()


@router.get(
    "/index/stats",
    response_model=IndexStatsResponse,
    tags=["index"],
    summary="Live index statistics (real numbers only)",
)
def index_stats(request: Request) -> IndexStatsResponse:
    services: Services = request.app.state.services
    stats = services.index.get_stats()
    return IndexStatsResponse(
        num_docs=stats.num_docs,
        segment_count=services.index.segment_count,
        manifest_version=services.index.manifest_version,
        fields={
            name: FieldStatsResponse(
                doc_count=field.doc_count,
                total_tokens=field.total_tokens,
                avg_length=field.avg_length,
            )
            for name, field in sorted(stats.fields.items())
        },
    )
