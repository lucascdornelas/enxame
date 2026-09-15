from __future__ import annotations

import pytest

from enxame.blueprints.catalog import (
    TEMPLATES_DIR,
    TemplateNotFoundError,
    get_official_template,
    list_official_templates,
)
from enxame.domain.blueprints import Blueprint
from enxame.services.blueprint_importer import validate_blueprint_integrity

ALL_TEMPLATE_PATHS = sorted(TEMPLATES_DIR.glob("*.yaml"))
OFFICIAL_SLUGS = [p.stem for p in ALL_TEMPLATE_PATHS]


def test_list_official_templates_returns_all_portfolios():
    templates = list_official_templates()
    assert len(templates) == 8
    slugs = [t.slug for t in templates]
    for expected in OFFICIAL_SLUGS:
        assert expected in slugs


def test_list_official_templates_filter_by_category():
    vendas = list_official_templates(category="Vendas")
    assert len(vendas) == 2
    assert all(t.category == "Vendas" for t in vendas)
    assert {t.slug for t in vendas} == {
        "sdr-qualificacao-agendamento",
        "reativacao-leads-churn-recovery",
    }


def test_list_official_templates_filter_by_search():
    results = list_official_templates(search="bancaria")
    assert len(results) == 1
    assert results[0].slug == "conciliacao-fiscal-bancaria"

    results_sdr = list_official_templates(search="SDR")
    assert len(results_sdr) == 1
    assert results_sdr[0].slug == "sdr-qualificacao-agendamento"


def test_list_official_templates_filter_by_tag():
    results = list_official_templates(tag="rag")
    assert any(t.slug == "cs-suporte-l1-l2-acoes" for t in results)


def test_get_official_template_success():
    detail = get_official_template("sdr-qualificacao-agendamento")
    assert detail.slug == "sdr-qualificacao-agendamento"
    assert detail.title == "SDR B2B Autônomo com Enriquecimento e Agendamento"
    assert detail.category == "Vendas"
    assert detail.difficulty == "Intermediário"
    assert "Google Calendar" in detail.required_integrations
    assert len(detail.variables) >= 3
    assert isinstance(detail.blueprint, Blueprint)
    assert len(detail.raw_yaml) > 0


def test_get_official_template_not_found():
    with pytest.raises(TemplateNotFoundError) as exc_info:
        get_official_template("unknown-template-slug")
    assert "unknown-template-slug" in str(exc_info.value)


@pytest.mark.parametrize("slug", OFFICIAL_SLUGS)
def test_official_template_yaml_conformity_and_referential_integrity(slug: str):
    detail = get_official_template(slug)
    blueprint = detail.blueprint

    # 1. Blueprint schema conformity
    assert blueprint.version == "3.0"
    assert blueprint.metadata.title or blueprint.metadata.name
    assert blueprint.metadata.category in ["Vendas", "Atendimento", "Financeiro", "DevOps", "RH"]
    assert blueprint.metadata.difficulty in ["Iniciante", "Intermediário", "Avançado"]
    assert blueprint.metadata.estimated_setup_time is not None
    assert len(blueprint.metadata.required_integrations) > 0
    assert blueprint.metadata.roi_highlight is not None

    # 2. Referential integrity and variable completeness check
    # We pass dummy values for all required variables so integrity checks pass
    mock_variable_values = {v.name: "test_val" for v in blueprint.variables}
    validate_blueprint_integrity(blueprint, variable_values=mock_variable_values)

    # 3. Reachability & connectivity check: every agent must be connected
    # (either directly targeted by a trigger, chained from another agent, or delegated to)
    triggered_agents = {t.agent for t in blueprint.triggers}
    delegated_agents = {d.agent for a in blueprint.agents for d in a.delegates}
    connected_agents = triggered_agents | delegated_agents

    for agent in blueprint.agents:
        assert agent.name in connected_agents, (
            f"Agent '{agent.name}' in template '{slug}' is disconnected "
            f"(not targeted by any trigger and not delegated to by any coordinator agent)"
        )
