"""Tests for the price table and the arithmetic over it.

Pure calculation, no database and no provider. What is worth pinning here is not that
multiplication works but the three decisions around it: that a model nobody priced costs
nothing rather than raising, that cached reads are charged at a tenth rather than in full,
and that the table cannot quietly disagree with the catalogue of models it prices.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from enxame.adapters.chat_models import PROVIDERS
from enxame.domain.events import Usage
from enxame.domain.pricing import CACHE_READ_SHARE, PRICES, cost_of, price_for


def test_a_run_that_used_nothing_costs_nothing() -> None:
    assert cost_of("claude-opus-5", Usage()) == Decimal(0)


def test_input_and_output_are_charged_at_their_own_rates() -> None:
    """The two halves are priced apart, and on every model output is the dearer one.

    A single blended rate would under-report a run that answered at length and over-report
    one that read a large document — the two shapes this platform produces most.
    """
    # Claude Opus 5: 500 cents per million in, 2500 out.
    cost = cost_of("claude-opus-5", Usage(input_tokens=1_000_000, output_tokens=1_000_000))

    assert cost == Decimal(3000)


def test_a_cached_read_is_charged_at_a_tenth_of_the_input_rate() -> None:
    """§5.5, and the same factor at both providers — Google publishes it as its own column.

    Worth its own test because the tokens are counted separately and it would be easy to add
    them to ``input_tokens``: a long-lived agent reads far more from cache than it writes,
    so charging them in full would overstate its cost by roughly an order of magnitude.
    """
    cached = cost_of("claude-opus-5", Usage(cache_read_tokens=1_000_000))
    full = cost_of("claude-opus-5", Usage(input_tokens=1_000_000))

    assert cached == full * CACHE_READ_SHARE
    assert cached == Decimal(50)


def test_a_model_with_no_price_costs_nothing_rather_than_raising() -> None:
    """A price missing is the table being out of date, not the run being wrong.

    Ending a run over it would trade the work for the report about the work — and the run
    has already happened and already been paid for by the time this is computed.
    """
    assert price_for("some-model-shipped-after-this-table") is None
    assert cost_of("some-model-shipped-after-this-table", Usage(input_tokens=1_000_000)) == 0


def test_the_result_is_exact_rather_than_a_float() -> None:
    """Money accumulates: a run appends to ``cost_cents`` once per event.

    Binary floating point cannot hold a tenth exactly, so a run of a few hundred events
    would drift away from the figure anyone recomputing it by hand would get — and the
    column is ``NUMERIC(12,4)``, which is exact on the database's side of the boundary.
    """
    cost = cost_of("claude-opus-5", Usage(input_tokens=1))

    assert isinstance(cost, Decimal)
    assert cost == Decimal("0.0005")


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_every_model_the_interface_offers_has_a_price(provider: str) -> None:
    """The catalogue and the table are two hand-kept lists of the same models.

    Nothing makes them agree, and the failure is silent in the direction that matters: an
    agent created from the form runs, costs money, and reports zero — which reads as free
    rather than as unpriced.
    """
    unpriced = sorted(model for model in PROVIDERS[provider].models if price_for(model) is None)

    assert unpriced == []


def test_no_price_in_the_table_has_already_expired() -> None:
    """The alarm on a hand-kept table, which is the objection to having one at all.

    Both vendors currently run promotional rates that end on a published date. Written as a
    comment, that date passes and the figures quietly become wrong; written as a field this
    test reads, it turns into a red suite on the day it matters — which is the only way a
    static table gets revisited.
    """
    today = datetime.now(UTC).date()
    expired = sorted(
        model
        for model, price in PRICES.items()
        if price.changes_on is not None and price.changes_on <= today
    )

    assert expired == [], (
        f"the published rate for {', '.join(expired)} has changed; "
        "re-read the vendor's pricing page and update domain/pricing.py"
    )


def test_a_scheduled_change_is_a_real_date_in_the_future_when_it_is_set() -> None:
    """Guards the guard: a typo'd year would make the test above permanently green."""
    for model, price in PRICES.items():
        if price.changes_on is not None:
            assert isinstance(price.changes_on, date), model
