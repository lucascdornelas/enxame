"""Tests for the transform tool executor.

Nothing here touches a network or a database. The step reader is a double keyed by
``(run_id, ordinal)`` — the same pair the real query filters on — because the guarantee
worth having is not "a step was found" but "a step *of this run* was found", and only a
double that can hold two runs' steps at once can tell those apart.

The point of the tool is what it does *not* do: the referenced step's data never returns
to the model's context. So the assertions are mostly about the small result, and about
every way of asking for the wrong thing coming back as a readable refusal rather than an
exception — the executor's contract is the dispatcher's contract (invariant I1).
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from enxame.adapters.transform_tool import TRUNCATION_NOTICE, TransformExecutor
from enxame.domain.models import Tool, ToolKind
from enxame.domain.protocols import ToolContext

RUN = "0192f0c0-0000-7000-8000-00000000aa01"
OTHER_RUN = "0192f0c0-0000-7000-8000-00000000aa02"

IN_RUN = ToolContext(run_id=RUN)
NO_RUN = ToolContext()

ORDERS = [
    {"id": "a", "status": "late", "value": 10},
    {"id": "b", "status": "on_time", "value": 20},
    {"id": "c", "status": "late", "value": 5},
]


class FakeSteps:
    """Steps addressed the way the real query addresses them: by run *and* ordinal."""

    def __init__(self, steps: dict[tuple[str, int], dict[str, Any]] | None = None) -> None:
        self._steps = steps or {}
        self.asked: list[tuple[str, int]] = []

    async def payload_at(self, run_id: str, ordinal: int) -> dict[str, Any] | None:
        self.asked.append((run_id, ordinal))
        return self._steps.get((run_id, ordinal))


@pytest.fixture(autouse=True)
def base_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The settings the executor reads at construction time, for its two ceilings."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")


def tool_result_step(payload: Any, is_error: bool = False) -> dict[str, Any]:
    """A ``tool_result`` step as ``run_steps.payload`` actually stores one."""
    return {
        "tool_use_id": "call-1",
        "is_error": is_error,
        "content": payload if isinstance(payload, str) else json.dumps(payload),
    }


def make_tool(expression: str = "data", **config: Any) -> Tool:
    return Tool(
        id="0192f0c0-0000-7000-8000-00000000bb01",
        kind=ToolKind.TRANSFORM,
        name="summarise_orders",
        description="Aggregates orders. Use it after fetching a list of them.",
        input_schema={"type": "object", "properties": {}},
        config={"expression": expression, **config},
    )


def executor(steps: FakeSteps | None = None, **kwargs: Any) -> TransformExecutor:
    return TransformExecutor(steps=steps or FakeSteps(), **kwargs)


# --- Resolving what to transform --------------------------------------------------


async def test_inline_data_is_evaluated_against_the_expression() -> None:
    """The document is ``{"data": <origin>}``, which is what every expression is written
    against."""
    result = await executor().execute(
        make_tool("data[?status == 'late'] | {count: length(@), total: sum(@[].value)}"),
        {"data": ORDERS},
        IN_RUN,
    )

    assert result.is_error is False
    assert json.loads(result.content) == {"count": 2, "total": 15}


async def test_a_source_step_is_read_from_the_current_run() -> None:
    """The whole reason the tool is useful: the data never travels through the context.

    The model names an ordinal; the bytes come from ``run_steps`` and only the small
    result goes back.
    """
    steps = FakeSteps({(RUN, 3): tool_result_step({"orders": ORDERS})})

    result = await executor(steps).execute(
        make_tool("data.orders[?status == 'late'] | length(@)"), {"source_step": 3}, IN_RUN
    )

    assert result.is_error is False
    assert json.loads(result.content) == 2
    assert steps.asked == [(RUN, 3)]


async def test_a_step_belonging_to_another_run_is_not_found() -> None:
    """A boundary of isolation, and it is the query's ``WHERE`` that enforces it.

    The step exists — it simply belongs to a different run. Asking by ordinal alone would
    return it, and one agent would be reading another's history.
    """
    steps = FakeSteps({(OTHER_RUN, 3): tool_result_step({"orders": ORDERS})})

    result = await executor(steps).execute(make_tool(), {"source_step": 3}, IN_RUN)

    assert result.is_error is True
    assert "3" in result.content
    assert steps.asked == [(RUN, 3)]


async def test_a_source_step_outside_a_run_is_refused_with_a_usable_message() -> None:
    """``POST /tools/{id}/test`` has no run, so there is no history to point into.

    The message has to say what *does* work, because the operator is at a form and the
    alternative — inline data — is one field away.
    """
    result = await executor().execute(make_tool(), {"source_step": 3}, NO_RUN)

    assert result.is_error is True
    assert "data" in result.content


async def test_a_missing_step_is_an_actionable_error() -> None:
    """The agent typically corrects the ordinal, so the ordinal has to be in the text."""
    result = await executor().execute(make_tool(), {"source_step": 7}, IN_RUN)

    assert result.is_error is True
    assert "7" in result.content


async def test_a_step_whose_call_failed_is_refused_rather_than_transformed() -> None:
    """A failed tool result is "no usable payload", and transforming it produces nonsense.

    The stored content of a failed call is an error message. Running an aggregation over
    it yields ``null``, which the model reads as "there were none" — a wrong answer that
    looks like a right one. Refusing names the real problem: the step it should look at.
    """
    steps = FakeSteps(
        {(RUN, 2): tool_result_step("the order service is unavailable", is_error=True)}
    )

    result = await executor(steps).execute(make_tool(), {"source_step": 2}, IN_RUN)

    assert result.is_error is True
    assert "2" in result.content


async def test_pointing_at_the_call_instead_of_its_result_says_so_and_says_where() -> None:
    """Observed live, three times in one run, and the run still reported success.

    A tool call and its result are two steps, and the call comes first — so "the step where
    I fetched the forecast" is, to a model, the ordinal of the *call*. Its payload has no
    ``content``, so the old behaviour handed the call's own bookkeeping to the expression and
    the failure arrived as ``In function max(), invalid type for value: None`` — a JMESPath
    type error that says nothing about having pointed one step too early.

    The model then re-fetched and tried again, twice, paying for the HTTP call each time,
    before answering from the raw JSON in its context — which is the one thing ``source_step``
    exists to avoid. Naming the next ordinal is what turns three wasted iterations into one
    correction.
    """
    steps = FakeSteps({(RUN, 1): {"tool_name": "get_forecast", "tool_use_id": "c1", "input": {}}})

    result = await executor(steps).execute(make_tool(), {"source_step": 1}, IN_RUN)

    assert result.is_error is True
    assert "get_forecast" in result.content
    # The ordinal to correct to, not merely a complaint about the one given.
    assert "2" in result.content


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        ({"source_step": 1, "data": ORDERS}, "both"),
        ({}, "neither"),
    ],
)
async def test_source_step_and_data_are_mutually_exclusive(
    payload: dict[str, Any], reason: str
) -> None:
    """Both or neither is a malformed call, and the model can fix it on the next turn.

    Silently preferring one would make the tool's behaviour depend on a precedence rule
    nobody wrote down, and the model would have no way to notice it picked the other one.
    """
    steps = FakeSteps({(RUN, 1): tool_result_step({"orders": ORDERS})})

    result = await executor(steps).execute(make_tool(), payload, IN_RUN)

    assert result.is_error is True, reason
    assert steps.asked == []


# --- The limits, which are the reason this is safe without a sandbox --------------


async def test_output_above_the_ceiling_is_truncated_and_says_so() -> None:
    """Silence would leave the model treating a fragment as the whole answer."""
    result = await executor().execute(
        make_tool("data", max_output_bytes=100), {"data": ["x" * 500]}, IN_RUN
    )

    body = result.content.removesuffix(TRUNCATION_NOTICE)
    assert result.is_error is False
    assert len(body.encode()) <= 100
    assert body != result.content, "the notice is what stops a fragment reading as the whole"


async def test_input_above_the_ceiling_is_refused_without_evaluating() -> None:
    """The real defence against a pathological expression, since the timeout frees only
    the caller.

    A filter over a large collection is what makes an expression expensive, so bounding
    the collection bounds the work — and bounding it *before* evaluation is the half that
    costs no CPU at all.
    """
    result = await executor(max_input_bytes=200).execute(
        make_tool("data[?a > `0`]"), {"data": [{"a": 1} for _ in range(200)]}, IN_RUN
    )

    assert result.is_error is True
    assert "large" in result.content or "limit" in result.content


async def test_a_slow_expression_is_cut_off_by_the_timeout() -> None:
    """The ceiling on evaluation time (§7.3.3), with the caveat the module states.

    It frees this coroutine; the thread underneath keeps running to completion. That is
    the honest limit of interrupting synchronous Python, and the input ceiling above is
    what actually bounds the damage.
    """
    big = [{"a": index} for index in range(5000)]

    result = await executor(timeout_seconds=0.001, max_input_bytes=10_000_000).execute(
        make_tool("data[?a > `0`] | length(@)"), {"data": big}, IN_RUN
    )

    assert result.is_error is True
    assert "too long" in result.content or "timed out" in result.content


async def test_an_expression_that_fails_at_evaluation_is_reported_not_raised() -> None:
    """A valid expression can still fail on the data it meets — the contract holds anyway."""
    result = await executor().execute(make_tool("sum(data)"), {"data": ["not a number"]}, IN_RUN)

    assert result.is_error is True


async def test_the_executor_refuses_a_tool_of_another_kind() -> None:
    """The dispatcher routes by kind, and a mismatch means the registry is wrong.

    Reported rather than raised, like every other failure here: the agent cannot fix a
    misconfigured registry mid-run, but a run should not end because of it either.
    """
    http = Tool(
        id="0192f0c0-0000-7000-8000-00000000bb02",
        kind=ToolKind.HTTP,
        name="get_order",
        description="Looks up an order.",
        input_schema={"type": "object", "properties": {}},
        config={"method": "GET", "url_template": "https://api.x.com/o"},
    )

    result = await executor().execute(http, {"data": []}, IN_RUN)

    assert result.is_error is True
    assert "transform" in result.content
