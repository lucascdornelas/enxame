"""How an agent's system prompt is assembled (§4.3.1).

The order is not presentation. Blocks 1–3 change only when somebody edits the agent, and
block 4 changes after every successful run — so putting the memory anywhere but last throws
away the cached prefix on every execution, at every provider that caches one. Nothing fails
when it is wrong: the runs cost more and the cache-read counter stays at zero, which is a
number nobody looks at until the bill arrives.
"""

from __future__ import annotations

from enxame.domain.models import MEMORY_MAX_CHARS, Agent, KnowledgeBaseRef


def a_base(**overrides) -> KnowledgeBaseRef:
    fields = {
        "id": "kb-1",
        "name": "runbooks",
        "description": "Operational runbooks: how each process is meant to go.",
        "embedding_provider": "fastembed",
        "embedding_model": "a-model",
        "embedding_dim": 384,
    }
    fields.update(overrides)
    return KnowledgeBaseRef(**fields)


def an_agent(**overrides) -> Agent:
    fields = {
        "id": "0192f0c0-0000-7000-8000-000000000051",
        "name": "support",
        "objective": "You answer questions about orders.",
    }
    fields.update(overrides)
    return Agent(**fields)


def test_an_agent_with_nothing_but_an_objective_says_only_that() -> None:
    assert an_agent().system_prompt() == "You answer questions about orders."


def test_guidance_follows_the_objective() -> None:
    prompt = an_agent(guidance="Be brief.").system_prompt()

    assert prompt.index("You answer") < prompt.index("Be brief.")


def test_the_bases_are_named_before_anything_that_changes_per_run() -> None:
    """Block 3 of §4.3.1: stable per agent, so it belongs inside the cached prefix.

    It repeats what ``search_knowledge_base``'s own description says, and the repetition is
    the point: the tool description decides *whether* to search, while this tells the agent
    the documents exist at all — including on the turn where it is deciding whether it needs
    them.
    """
    prompt = an_agent(
        guidance="Be brief.",
        knowledge_bases=[a_base(), a_base(id="kb-2", name="policies", description="Refunds.")],
        memory_summary="The customer prefers email.",
    ).system_prompt()

    assert "runbooks" in prompt
    assert "Refunds." in prompt
    assert prompt.index("runbooks") < prompt.index("The customer prefers email.")
    assert prompt.index("Be brief.") < prompt.index("runbooks")


def test_the_memory_comes_last_because_it_is_the_part_that_changes() -> None:
    """The cache boundary, asserted as an order.

    Everything above it changes when the agent is edited; this changes after every successful
    run. Moving it earlier invalidates the prefix on every execution and nothing reports it.
    """
    prompt = an_agent(
        guidance="Be brief.",
        knowledge_bases=[a_base()],
        memory_summary="The customer prefers email.",
    ).system_prompt()

    assert prompt.rstrip().endswith("The customer prefers email.")


def test_a_memory_that_is_empty_adds_no_block_at_all() -> None:
    """Not an empty heading. A labelled section with nothing under it reads, to a model, as
    a statement that nothing is known — which is different from having no section."""
    assert "memory" not in an_agent(memory_summary="").system_prompt().lower()
    assert "memory" not in an_agent(memory_summary=None).system_prompt().lower()


def test_memory_that_is_switched_off_is_not_in_the_prompt_even_if_one_is_stored() -> None:
    """Switching memory off has to stop it being *read*, not only being written.

    Only stopping the writes would leave the last summary in front of the model for ever,
    with the switch reporting that memory is off.
    """
    prompt = an_agent(
        memory_enabled=False, memory_summary="The customer prefers email."
    ).system_prompt()

    assert "prefers email" not in prompt


def test_the_summary_is_capped_where_it_is_read_as_well_as_where_it_is_written() -> None:
    """The write truncates; this is the second guard, over a row written by something else.

    A summary that grew past the ceiling would be paid for on every call of every run — the
    one place in this system where a single bad row costs money indefinitely.
    """
    prompt = an_agent(memory_summary="x" * (MEMORY_MAX_CHARS * 2)).system_prompt()

    assert len(prompt) < MEMORY_MAX_CHARS * 2
