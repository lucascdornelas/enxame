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


def _seed_source() -> str:
    from pathlib import Path

    return Path(seed.__file__).read_text(encoding="utf-8")
