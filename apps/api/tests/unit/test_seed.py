"""The seed's decisions, as facts about the module rather than about a database.

Two of them are worth pinning. The **trigger is disabled**, which is the line that stops a
demonstration instance spending somebody's provider quota while they read the README — phases
2 and 3 each lost a day's quota to a schedule left running, and this is the same mistake
shipped to every new deployment at once. And the **tool needs no key**, which is what makes
`make seed` work on an instance that has configured nothing.

What is not asserted here is that it writes rows. That needs Postgres and belongs to the
integration suite; what these cover is the content, which is where the judgement is.
"""

from __future__ import annotations

import re

from enxame import seed


def test_the_seeded_trigger_is_disabled() -> None:
    """The one line in the module that is about somebody else's bill.

    A cron firing every morning on an instance nobody is watching is exactly the shape that
    cost this project a day's quota twice. Enabling it is one click, and it should be a click
    somebody makes on purpose.
    """
    source = _seed_source()
    trigger = source[source.index("TriggerRow(") :]
    assert "enabled=False" in trigger[: trigger.index(")\n")]


def test_the_seeded_tool_needs_no_credential() -> None:
    """`make seed` has to work before anything is configured, or it is not the first command
    somebody runs — it is one they run after reading about environment variables."""
    assert "secret_env" not in seed.TOOL_CONFIG
    assert seed.TOOL_CONFIG["url_template"].startswith("https://")


def test_the_seeded_tool_says_when_to_use_it_and_when_not_to() -> None:
    """The description is what the model reads to decide whether to call the tool at all, and
    the seed is the example every operator copies. One that only named the endpoint would
    teach the habit that makes an agent ignore its tools."""
    assert "Use it" in seed.TOOL_DESCRIPTION
    assert "not" in seed.TOOL_DESCRIPTION


def test_the_seeded_agent_takes_the_deployment_s_own_model() -> None:
    """Pinning one would create an agent that fails on the first run of any deployment
    holding the other vendor's key."""
    source = _seed_source()
    assert "provider=settings.default_provider" in source
    assert "model=settings.default_model" in source


def test_the_seeded_alias_is_something_a_tool_may_be_called() -> None:
    """It is concatenated into ``delegate_to_<alias>`` and handed to a provider, so a space or
    a capital here is a call the vendor refuses — discovered inside a run rather than at
    registration, on the instance somebody is evaluating the product on."""
    assert re.fullmatch(r"[a-z0-9_]{1,32}", seed.SUBAGENT_ALIAS)


def test_the_seeded_hint_says_what_to_send_and_what_not_to() -> None:
    """The hint is the only text the model reads when deciding whether to delegate, exactly as
    a tool's description is. The seed is the example every operator copies, and one that only
    named the subagent would teach the habit that makes a coordinator ignore it."""
    assert "Send it" in seed.SUBAGENT_TASK_HINT
    assert "Do not send it" in seed.SUBAGENT_TASK_HINT


def test_the_seeded_hint_says_the_subagent_cannot_see_the_conversation() -> None:
    """Context isolation is the reason delegation exists (§3.5.4) and the rule the coordinator
    has to know to write a usable task: one that says "and that document" names nothing."""
    assert "cannot see this conversation" in seed.SUBAGENT_TASK_HINT


def test_the_agent_the_readme_sends_people_to_is_nobody_s_subagent() -> None:
    """Being delegated to costs an agent two things — it cannot be deleted while the link
    exists, and it cannot be given subagents of its own. Both are correct refusals, and both
    would arrive as a surprise on the one agent a newcomer is told to run first."""
    source = _seed_source()
    delegation = source[source.index("AgentSubagentRow(") :]

    assert "subagent_id=subagent.id" in delegation[: delegation.index(")\n")]
    assert seed.SUBAGENT_NAME != seed.AGENT_NAME


def _seed_source() -> str:
    from pathlib import Path

    return Path(seed.__file__).read_text(encoding="utf-8")
