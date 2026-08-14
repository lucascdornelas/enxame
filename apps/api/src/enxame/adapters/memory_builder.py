"""The summariser: one cheap model call that folds a run into an agent's memory (§5.3).

**Compression, not reasoning.** The task is to keep what stays true and drop what does not,
so it runs on the provider's cheapest model rather than the agent's own — the same provider,
because a deployment holding one key would otherwise have no memory at all.

**The instructions ask for facts and refuse a chronology**, and that is the single most
consequential line in this module. A narrative of what happened in each run ages badly and
eats the character budget from the wrong end: the oldest entries are the most stable facts,
and they are the first thing a growing log pushes out. Within a few dozen runs the memory
becomes a diary of last week that has forgotten who approves invoices.

The strategy sits behind ``services.memory.MemoryBuilder``, so replacing it — with plain
concatenation, or with extracted facts in a vector store — is another implementation rather
than a change here.
"""

from __future__ import annotations

from collections.abc import Callable

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from enxame.adapters.chat_models import build_summary_model
from enxame.adapters.usage import usage_from
from enxame.domain.models import MEMORY_MAX_CHARS
from enxame.domain.pricing import cost_of
from enxame.services.memory import Summary

# What a summariser with no previous memory is told, rather than an empty section.
#
# An empty block reads as "nothing is known", which is a different claim from "this is the
# first run" — and the second one is what invites the model to write down the basics.
NO_MEMORY_YET = "None yet — this is the first run being summarised."


def summary_instructions() -> str:
    """The system message, kept as a function so a test can read exactly what is sent."""
    return (
        "You maintain the long-term memory of an automation agent. You are given the memory "
        "so far and the input and output of the run that just succeeded. Write the memory "
        "that should replace the current one.\n\n"
        "Keep: stable facts about the domain, preferences you have observed, and earlier "
        "failures together with how they were resolved.\n"
        "Drop: a chronological narrative of what happened. It ages badly and spends the "
        "budget on the least durable content — write what is true, not what occurred.\n\n"
        f"Answer with the memory itself and nothing else, under {MEMORY_MAX_CHARS} "
        "characters. No preamble, no headings, no explanation of what you changed."
    )


class ChatMemoryBuilder:
    """Summarises through the agent's provider's cheap model."""

    def __init__(
        self, build: Callable[[str], tuple[str, BaseChatModel]] = build_summary_model
    ) -> None:
        # Injected only by tests. The default resolves a key and constructs a client, which a
        # unit suite may not do.
        self._build = build

    async def summarise(
        self, *, provider: str, current: str | None, run_input: str, run_output: str
    ) -> Summary:
        model_name, model = self._build(provider)
        reply = await model.ainvoke(
            [
                SystemMessage(content=summary_instructions()),
                HumanMessage(content=self._payload(current, run_input, run_output)),
            ]
        )
        # Priced against the model that answered, which is the one that was billed. ``str``
        # because ``text`` hands back a library subclass of ``str``, and nothing above this
        # boundary should hold one.
        return Summary(text=str(reply.text), cost_cents=cost_of(model_name, usage_from(reply)))

    def _payload(self, current: str | None, run_input: str, run_output: str) -> str:
        return (
            f"Memory so far:\n{current or NO_MEMORY_YET}\n\n"
            f"The run's input:\n{run_input}\n\n"
            f"The run's output:\n{run_output}"
        )
