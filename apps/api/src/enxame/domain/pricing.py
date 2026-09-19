"""What a run cost, from the tokens it reported (spec §5.5).

Rates are in **cents per million tokens**, and the arithmetic is in ``Decimal``. Money that
accumulates cannot be held in binary floating point: a run appends to ``runs.cost_cents``
once per event, and the column on the other side of that write is ``NUMERIC(12,4)`` — exact.
A float would drift away from the figure anyone recomputing the same run by hand would get,
by an amount that grows with how busy the run was.

**Two hand-kept lists price the same models**, this one and each provider's ``models`` in
``adapters.chat_models``. Nothing makes them agree, and the disagreement is silent in the
direction that matters — a model the form offers but this table has never heard of runs,
costs money, and reports zero, which reads as free rather than as unpriced. A test walks the
catalogue and demands a price for every entry.

**Both vendors run promotional rates with a published end date.** ``changes_on`` records
that date so a test can fail on the day the figures stop being right, rather than leaving a
comment nobody re-reads. It is the alarm that makes a static table defensible.

**Sources, so the next reader can check rather than trust.** Anthropic: the model table in
the ``claude-api`` skill, read 2026-08-13. Google: ``ai.google.dev/gemini-api/docs/pricing``,
read 2026-08-13.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from enxame.domain.events import Usage

# What a cached input token costs, as a share of an uncached one.
#
# The design names the tenth (§5.5) and both vendors agree: Anthropic documents cache reads
# at roughly 0.1x base input, and Google publishes a context-caching column that is exactly
# a tenth of the input column on every model priced below. One constant rather than a third
# rate per entry, because a per-model copy would be twelve chances to mistype one number.
CACHE_READ_SHARE = Decimal("0.1")

TOKENS_PER_UNIT = Decimal(1_000_000)


@dataclass(frozen=True, slots=True)
class ModelPrice:
    """One model's published rates, in cents per million tokens.

    ``changes_on`` is the date the vendor has said these numbers stop applying — a
    promotional rate ending, a scheduled increase. ``None`` means no change is announced,
    which is not a promise that none is coming; it means nobody has told us a date.
    """

    input_cents: Decimal
    output_cents: Decimal
    changes_on: date | None = None


def _price(input_dollars: str, output_dollars: str, changes_on: date | None = None) -> ModelPrice:
    """Both vendors publish dollars per million tokens; the column stores cents.

    Written as a converter rather than as pre-multiplied literals so the table reads as the
    pricing page does — a reader comparing the two is checking `5.00` against `$5.00`, not
    against `500`, and that is the check most likely to actually happen.
    """
    return ModelPrice(
        input_cents=Decimal(input_dollars) * 100,
        output_cents=Decimal(output_dollars) * 100,
        changes_on=changes_on,
    )


PRICES: Mapping[str, ModelPrice] = {
    # --- Anthropic ---------------------------------------------------------------
    "claude-fable-5-1": _price("10.00", "50.00"),
    "claude-fable-5": _price("10.00", "50.00"),
    "claude-opus-5": _price("5.00", "25.00"),
    "claude-opus-4-8": _price("5.00", "25.00"),
    "claude-opus-4-7": _price("5.00", "25.00"),
    "claude-opus-4-6": _price("5.00", "25.00"),
    # The standard rate, not the $2/$10 introductory one running to 2026-08-31. A figure
    # that is too high for two weeks and right afterwards is the safer error of the two:
    # this number becomes the input to the monthly ceiling in Phase 4, and a ceiling fed an
    # under-estimate is a ceiling that does not hold.
    "claude-sonnet-5": _price("3.00", "15.00"),
    "claude-sonnet-4-6": _price("3.00", "15.00"),
    "claude-haiku-4-5": _price("1.00", "5.00"),
    # --- Google ------------------------------------------------------------------
    # Promotional through 2026-12-31, doubling to $1.50/$7.50 on 2027-01-01. Recorded rather
    # than pre-applied because it is the rate being charged today, and ``changes_on`` is what
    # turns the change into a failing test instead of a silent error.
    # One promotion covers the 3.6, 3.7 and 3.8 Flash line at the same figures, and the
    # output rate already includes thinking tokens — Google bills reasoning at the ordinary
    # output rate rather than a separate one, so there is nothing extra to model here.
    #
    # ``gemini-3.8-flash-cyber`` is deliberately absent, and not an oversight: it is $1.50 /
    # $7.50 with no promotional discount, twice what its name-alike charges today. It is not
    # in the catalogue, and this lookup is exact rather than by prefix, so the two cannot be
    # confused — but a future reader adding it must give it its own entry.
    "gemini-3.8-flash": _price("0.75", "3.75", changes_on=date(2027, 1, 1)),
    "gemini-3.7-flash": _price("0.75", "3.75", changes_on=date(2027, 1, 1)),
    "gemini-3.6-flash": _price("0.75", "3.75", changes_on=date(2027, 1, 1)),
    "gemini-3.5-flash": _price("1.50", "9.00"),
    "gemini-3.5-flash-lite": _price("0.30", "2.50"),
    # Google prices audio input higher than text on the Flash-Lite and 2.5 entries. Text is
    # what an agent turn is made of, so the text rate is the one recorded; a deployment
    # sending audio would under-report, and there is no path in this platform that does.
    "gemini-3.1-flash-lite": _price("0.25", "1.50"),
    "gemini-2.5-flash": _price("0.30", "2.50"),
    "gemini-2.5-flash-lite": _price("0.10", "0.40"),
}


def price_for(model: str) -> ModelPrice | None:
    """This model's rates, or ``None`` when the table has never heard of it.

    ``None`` rather than a raise, and rather than a zero-valued entry: the caller needs to
    tell "this model is free" from "nobody priced this model", and only one of those is
    worth telling an operator about.
    """
    return PRICES.get(model)


def cost_of(model: str, usage: Usage) -> Decimal:
    """What ``usage`` cost on ``model``, in cents. Zero for a model with no price.

    Zero rather than an exception, because of when this runs: the tokens have already been
    spent and the provider has already been paid by the time anyone asks what they cost.
    Raising here would end a run that succeeded, over the bookkeeping about it — trading the
    work for the report. Whoever *can* act on a missing price is told once per run by
    ``services.run_executor``, where the agent is in hand and the message can name the model.
    """
    price = price_for(model)
    if price is None:
        return Decimal(0)

    return (
        usage.input_tokens * price.input_cents
        + usage.cache_read_tokens * price.input_cents * CACHE_READ_SHARE
        + usage.output_tokens * price.output_cents
    ) / TOKENS_PER_UNIT
