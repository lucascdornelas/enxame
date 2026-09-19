"""Blueprint templates catalog routes."""

from __future__ import annotations

from fastapi import APIRouter, Query, status

from enxame.api.deps import RequireViewerDep
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import (
    TemplateDetailResponse,
    TemplateListResponse,
    TemplateSummaryResponse,
)
from enxame.blueprints.catalog import (
    TemplateNotFoundError,
    get_official_template,
    list_official_templates,
)

router = APIRouter(prefix="/blueprints", tags=["blueprints"])


@router.get("/templates", response_model=TemplateListResponse)
async def list_blueprint_templates(
    _auth: RequireViewerDep,
    category: str | None = Query(None, description="Filter by category"),
    search: str | None = Query(None, description="Search term in title, summary, tags"),
    tag: str | None = Query(None, description="Filter by tag"),
) -> TemplateListResponse:
    """Lists official pre-fabricated blueprint solutions."""
    summaries = list_official_templates(category=category, search=search, tag=tag)
    items = [
        TemplateSummaryResponse(
            slug=s.slug,
            title=s.title,
            summary=s.summary,
            category=s.category,
            difficulty=s.difficulty,
            estimated_setup_time=s.estimated_setup_time,
            required_integrations=s.required_integrations,
            roi_highlight=s.roi_highlight,
            tags=s.tags,
            author=s.author,
            architecture_preview=s.architecture_preview,
        )
        for s in summaries
    ]
    return TemplateListResponse(items=items)


@router.get("/templates/{slug}", response_model=TemplateDetailResponse)
async def get_blueprint_template(slug: str, _auth: RequireViewerDep) -> TemplateDetailResponse:
    """Retrieves full specification, variables schema, and blueprint YAML for an official template."""
    try:
        detail = get_official_template(slug)
    except TemplateNotFoundError as exc:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.TEMPLATE_NOT_FOUND,
            message=str(exc),
        ) from exc

    return TemplateDetailResponse(
        slug=detail.slug,
        title=detail.title,
        summary=detail.summary,
        category=detail.category,
        difficulty=detail.difficulty,
        estimated_setup_time=detail.estimated_setup_time,
        required_integrations=detail.required_integrations,
        roi_highlight=detail.roi_highlight,
        tags=detail.tags,
        author=detail.author,
        architecture_preview=detail.architecture_preview,
        variables=detail.variables,
        blueprint=detail.blueprint,
        raw_yaml=detail.raw_yaml,
    )
