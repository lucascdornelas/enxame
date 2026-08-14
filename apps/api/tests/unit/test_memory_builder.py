"""Tests for the summariser that actually calls a model.

No provider is contacted: the chat model is the same scripted double the graph tests use.
What is under test is the request — which model, what it is told to produce, and what the
call is recorded as costing.

The prompt assertions are not style checks. "Facts, not narrative" is the difference between
a memory that stays useful and one that becomes a chronology of every run, growing until it
hits the ceiling and then losing its oldest — and most stable — content first.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from langchain_core.messages import AIMessage

from enxame.adapters.memory_builder import ChatMemoryBuilder, summary_instructions
from enxame.domain.models import MEMORY_MAX_CHARS
from tests.fakes import FakeChatModel

USAGE = {
    "input_tokens": 1000,
    "output_tokens": 200,
    "total_tokens": 1200,
    "input_token_details": {"cache_read": 0},
}


def builder_over(model: FakeChatModel, name: str = "claude-haiku-4-5") -> ChatMemoryBuilder:
    return ChatMemoryBuilder(build=lambda provider: (name, model))


def a_reply(text: str = "The customer prefers email.") -> AIMessage:
    return AIMessage(content=text, usage_metadata=USAGE)


async def test_the_summary_is_what_the_model_wrote() -> None:
    model = FakeChatModel(responses=[a_reply()])

    summary = await builder_over(model).summarise(
        provider="anthropic", current=None, run_input="in", run_output="out"
    )

    assert summary.text == "The customer prefers email."


async def test_the_model_is_given_the_current_memory_and_the_run() -> None:
    """Incremental. Given only the run, each summary forgets everything before it."""
    model = FakeChatModel(responses=[a_reply()])

    await builder_over(model).summarise(
        provider="anthropic",
        current="Invoices are approved by Ana.",
        run_input="who approves invoices?",
        run_output="Ana does.",
    )

    sent = "\n".join(str(message.content) for message in model.calls[0])
    assert "Invoices are approved by Ana." in sent
    assert "who approves invoices?" in sent
    assert "Ana does." in sent


async def test_an_agent_with_no_memory_yet_is_said_to_have_none() -> None:
    """Rather than an empty section, which reads as "nothing is known" — a different claim
    from "this is the first run"."""
    model = FakeChatModel(responses=[a_reply()])

    await builder_over(model).summarise(
        provider="google", current=None, run_input="in", run_output="out"
    )

    sent = "\n".join(str(message.content) for message in model.calls[0])
    assert "None" in sent or "nothing" in sent.lower()


def test_the_instructions_ask_for_facts_and_refuse_a_chronology() -> None:
    """§5.3, in the prompt rather than only in the design document.

    A chronological narrative ages badly and eats the character budget: the oldest entries
    are the most stable facts, and they are the first thing a growing log pushes out.
    """
    instructions = summary_instructions()

    assert "narrative" in instructions.lower() or "chronolog" in instructions.lower()
    assert str(MEMORY_MAX_CHARS) in instructions
    assert "fact" in instructions.lower()


async def test_the_call_is_priced_against_the_model_that_answered() -> None:
    """The cheap model, not the agent's own.

    Priced with the summariser's model name because that is what was billed — using the
    agent's would report a Haiku call at Opus rates on every successful run.
    """
    model = FakeChatModel(responses=[a_reply()])

    summary = await builder_over(model, name="claude-haiku-4-5").summarise(
        provider="anthropic", current=None, run_input="in", run_output="out"
    )

    assert summary.cost_cents > Decimal(0)


async def test_a_model_with_no_published_price_costs_zero_rather_than_failing() -> None:
    """The same choice ``cost_of`` makes for a run: the tokens are already spent."""
    model = FakeChatModel(responses=[a_reply()])

    summary = await builder_over(model, name="a-model-nobody-priced").summarise(
        provider="anthropic", current=None, run_input="in", run_output="out"
    )

    assert summary.cost_cents == Decimal(0)


async def test_a_provider_this_deployment_cannot_call_raises_rather_than_writing() -> None:
    """The real builder resolves a key. A deployment holding no key for this agent's provider
    has no summariser for it, and the caller's retry is what decides how loudly that is said.
    """
    with pytest.raises(Exception):  # noqa: B017 - the type is the provider layer's
        await ChatMemoryBuilder().summarise(
            provider="no-such-provider", current=None, run_input="in", run_output="out"
        )
