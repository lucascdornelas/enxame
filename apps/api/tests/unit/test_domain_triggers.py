"""What a trigger has to be before anything is allowed to store one.

The conditional rules per type are the whole subject here. They are stated twice on
purpose — as ``CHECK`` constraints in the migration and as validators on this model — and
the division of labour is that the database is the guarantee while this is the sentence an
operator reads. A test that only exercised the database would leave the sentence unwritten.
"""

from __future__ import annotations

import pytest

from enxame.domain.models import RunStatus, Trigger, TriggerType, new_webhook_token

AGENT = "0192f0c0-0000-7000-8000-0000000000a1"
SOURCE = "0192f0c0-0000-7000-8000-0000000000a2"


def cron(**overrides: object) -> Trigger:
    fields: dict[str, object] = {
        "id": "0192f0c0-0000-7000-8000-000000000001",
        "name": "nightly",
        "type": TriggerType.CRON,
        "agent_id": AGENT,
        "input_template": "Check yesterday's orders.",
        "cron_expression": "0 8 * * *",
        "timezone": "America/Sao_Paulo",
    }
    return Trigger(**(fields | overrides))


def test_cron_trigger_is_accepted_with_an_expression_and_a_timezone():
    trigger = cron()
    assert trigger.enabled is True
    assert trigger.on_status == [RunStatus.SUCCEEDED]


def test_cron_trigger_without_an_expression_is_refused():
    with pytest.raises(ValueError, match="cron_expression"):
        cron(cron_expression=None)


def test_cron_trigger_with_an_unparseable_expression_is_refused():
    with pytest.raises(ValueError, match="cron_expression"):
        cron(cron_expression="not a cron expression")


def test_cron_trigger_without_a_timezone_is_refused():
    with pytest.raises(ValueError, match="timezone"):
        cron(timezone=None)


def test_cron_trigger_with_a_timezone_outside_the_iana_database_is_refused():
    # A ``ZoneInfo`` for an unknown key raises ``ZoneInfoNotFoundError``, which is a
    # ``KeyError`` — so the model has to convert it. Pydantic turns a ``ValueError`` from a
    # validator into a 422 naming the field and lets anything else out as a 500.
    with pytest.raises(ValueError, match="timezone"):
        cron(timezone="America/Sao Paulo")


def test_webhook_trigger_carries_a_token():
    trigger = Trigger(
        id="0192f0c0-0000-7000-8000-000000000002",
        name="order created",
        type=TriggerType.WEBHOOK,
        agent_id=AGENT,
        input_template="New order: {{ payload.order_id }}",
        webhook_token=new_webhook_token(),
    )
    assert trigger.webhook_token


def test_webhook_trigger_without_a_token_is_refused():
    with pytest.raises(ValueError, match="webhook_token"):
        Trigger(
            id="0192f0c0-0000-7000-8000-000000000003",
            name="order created",
            type=TriggerType.WEBHOOK,
            agent_id=AGENT,
            input_template="New order: {{ payload.order_id }}",
        )


def test_a_fresh_webhook_token_is_unguessable_and_never_repeats():
    # The token *is* the authentication on a public endpoint, so both properties are
    # load-bearing: 32 bytes of ``secrets`` entropy, and a different one every call.
    tokens = {new_webhook_token() for _ in range(100)}
    assert len(tokens) == 100
    assert all(len(token) >= 40 for token in tokens)


def test_every_type_requires_an_input_template():
    with pytest.raises(ValueError, match="input_template"):
        cron(input_template="")


def test_agent_completion_trigger_requires_a_source_agent():
    with pytest.raises(ValueError, match="source_agent_id"):
        Trigger(
            id="0192f0c0-0000-7000-8000-000000000004",
            name="notify on failure",
            type=TriggerType.AGENT_COMPLETION,
            agent_id=AGENT,
            input_template="The previous agent said: {{ source.output }}",
        )


def test_agent_completion_trigger_defaults_to_firing_on_success():
    trigger = Trigger(
        id="0192f0c0-0000-7000-8000-000000000005",
        name="then summarise",
        type=TriggerType.AGENT_COMPLETION,
        agent_id=AGENT,
        source_agent_id=SOURCE,
        input_template="{{ source.output }}",
    )
    assert trigger.on_status == [RunStatus.SUCCEEDED]


def test_agent_completion_trigger_may_fire_on_failure():
    # Chaining from a failure is legitimate — an error-notification agent — so it has to be
    # expressible rather than merely tolerated.
    trigger = Trigger(
        id="0192f0c0-0000-7000-8000-000000000006",
        name="alert on failure",
        type=TriggerType.AGENT_COMPLETION,
        agent_id=AGENT,
        source_agent_id=SOURCE,
        on_status=[RunStatus.FAILED, RunStatus.EXHAUSTED],
        input_template="{{ source.error }}",
    )
    assert RunStatus.EXHAUSTED in trigger.on_status


def test_an_empty_on_status_is_refused():
    # A trigger that can never fire is almost always a mistake, and it is far cheaper to
    # refuse at registration than to investigate afterwards why nothing ever ran.
    with pytest.raises(ValueError, match="on_status"):
        Trigger(
            id="0192f0c0-0000-7000-8000-000000000007",
            name="never",
            type=TriggerType.AGENT_COMPLETION,
            agent_id=AGENT,
            source_agent_id=SOURCE,
            on_status=[],
            input_template="{{ source.output }}",
        )


def test_a_manual_trigger_needs_none_of_the_conditional_fields():
    trigger = Trigger(
        id="0192f0c0-0000-7000-8000-000000000008",
        name="by hand",
        type=TriggerType.MANUAL,
        agent_id=AGENT,
        input_template="Run the weekly report.",
    )
    assert trigger.cron_expression is None
    assert trigger.webhook_token is None
