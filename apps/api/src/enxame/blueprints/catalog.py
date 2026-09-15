"""Official blueprint catalog repository and loader.

Discovers and validates pre-fabricated canonical blueprint solutions packaged
under enxame/blueprints/templates/.
"""

from __future__ import annotations

import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from enxame.domain.blueprints import Blueprint, BlueprintVariable

TEMPLATES_DIR = Path(__file__).parent / "templates"


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


class TemplateNotFoundError(ValueError):
    """Raised when an official template slug is not found in the catalog."""


class TemplateSummary(BaseModel):
    slug: str
    title: str
    summary: str
    category: str
    difficulty: str
    estimated_setup_time: str
    required_integrations: list[str] = Field(default_factory=list)
    roi_highlight: str | None = None
    tags: list[str] = Field(default_factory=list)
    author: str | None = None
    architecture_preview: dict[str, Any] | None = None


class TemplateDetail(TemplateSummary):
    variables: list[BlueprintVariable] = Field(default_factory=list)
    blueprint: Blueprint
    raw_yaml: str


def _build_architecture_preview(blueprint: Blueprint) -> dict[str, Any]:
    """Derives an architecture preview graph if one is not explicitly defined."""
    if blueprint.metadata.architecture_preview:
        return blueprint.metadata.architecture_preview

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    for trigger in blueprint.triggers:
        nodes.append({"id": trigger.name, "label": trigger.name, "type": "trigger"})
        edges.append({"from": trigger.name, "to": trigger.agent})

    for agent in blueprint.agents:
        nodes.append({"id": agent.name, "label": agent.name, "type": "agent"})
        for t in agent.tools:
            edges.append({"from": agent.name, "to": t})
        for kb in agent.knowledge_bases:
            edges.append({"from": agent.name, "to": kb})
        for del_entry in agent.delegates:
            edges.append({"from": agent.name, "to": del_entry.agent, "label": del_entry.alias})

    for tool in blueprint.tools:
        nodes.append({"id": tool.name, "label": tool.name, "type": "tool"})

    for kb in blueprint.knowledge_bases:
        nodes.append({"id": kb.name, "label": kb.name, "type": "knowledge_base"})

    return {"nodes": nodes, "edges": edges}


@lru_cache(maxsize=1)
def _load_all_templates() -> dict[str, TemplateDetail]:
    """Loads and caches all official templates from the templates directory."""
    templates: dict[str, TemplateDetail] = {}

    if not TEMPLATES_DIR.exists():
        return templates

    for yaml_path in sorted(TEMPLATES_DIR.glob("*.yaml")):
        slug = yaml_path.stem
        raw_text = yaml_path.read_text(encoding="utf-8")
        raw_data = yaml.safe_load(raw_text)
        if not isinstance(raw_data, dict):
            continue

        blueprint = Blueprint.model_validate(raw_data)
        meta = blueprint.metadata
        actual_slug = meta.slug or slug
        title = meta.title or meta.name
        summary = meta.summary or meta.description

        preview = meta.architecture_preview or _build_architecture_preview(blueprint)

        detail = TemplateDetail(
            slug=actual_slug,
            title=title,
            summary=summary,
            category=meta.category or "General",
            difficulty=meta.difficulty or "Beginner",
            estimated_setup_time=meta.estimated_setup_time or "5 minutes",
            required_integrations=meta.required_integrations,
            roi_highlight=meta.roi_highlight,
            tags=meta.tags,
            author=meta.author,
            architecture_preview=preview,
            variables=blueprint.variables,
            blueprint=blueprint,
            raw_yaml=raw_text,
        )
        templates[actual_slug] = detail

    return templates


def list_official_templates(
    category: str | None = None,
    search: str | None = None,
    tag: str | None = None,
) -> list[TemplateSummary]:
    """Lists all official templates, optionally filtered by category, search term, or tag."""
    all_templates = _load_all_templates()
    results: list[TemplateSummary] = []

    cat_filter = _strip_accents(category.strip().lower()) if category else None
    search_filter = _strip_accents(search.strip().lower()) if search else None
    tag_filter = _strip_accents(tag.strip().lower()) if tag else None

    for template in all_templates.values():
        if cat_filter and _strip_accents(template.category.lower()) != cat_filter:
            continue

        if tag_filter and not any(_strip_accents(t.lower()) == tag_filter for t in template.tags):
            continue

        if search_filter:
            searchable = _strip_accents(
                " ".join(
                    [
                        template.slug,
                        template.title,
                        template.summary,
                        template.category,
                        " ".join(template.tags),
                        " ".join(template.required_integrations),
                        template.roi_highlight or "",
                    ]
                ).lower()
            )
            if search_filter not in searchable:
                continue

        results.append(
            TemplateSummary(
                slug=template.slug,
                title=template.title,
                summary=template.summary,
                category=template.category,
                difficulty=template.difficulty,
                estimated_setup_time=template.estimated_setup_time,
                required_integrations=template.required_integrations,
                roi_highlight=template.roi_highlight,
                tags=template.tags,
                author=template.author,
                architecture_preview=template.architecture_preview,
            )
        )

    return results


def get_official_template(slug: str) -> TemplateDetail:
    """Retrieves full details and raw blueprint YAML for an official template."""
    all_templates = _load_all_templates()
    if slug not in all_templates:
        raise TemplateNotFoundError(f"Template '{slug}' not found in official catalog")
    return all_templates[slug]
