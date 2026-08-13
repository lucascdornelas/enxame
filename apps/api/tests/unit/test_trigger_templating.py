"""What a trigger's ``input_template`` does with a payload it did not choose.

The rule under test throughout is that resolution never fails. A webhook body is written by
somebody else's system and an ``agent_completion`` context by a run that may have produced
nothing, so every shape that can arrive has to produce a string — and the missing paths have
to come back as data, because the caller records them on the run's timeline.
"""

from __future__ import annotations

from enxame.adapters.trigger_templating import render_trigger_input


def test_resolves_a_top_level_key():
    text, missing = render_trigger_input("Order {{ payload.id }}", {"payload": {"id": "A-1"}})
    assert text == "Order A-1"
    assert missing == []


def test_resolves_a_nested_path():
    text, missing = render_trigger_input(
        "{{ payload.customer.name }} ordered {{ payload.items.0.sku }}",
        {"payload": {"customer": {"name": "Ana"}, "items": [{"sku": "X-9"}]}},
    )
    assert text == "Ana ordered X-9"
    assert missing == []


def test_tolerates_spacing_inside_the_braces():
    context = {"payload": {"id": "A-1"}}
    assert render_trigger_input("{{payload.id}}", context)[0] == "A-1"
    assert render_trigger_input("{{   payload.id   }}", context)[0] == "A-1"


def test_a_missing_path_resolves_to_the_empty_string_and_is_reported():
    # The whole decision of this module: stopping the run because one optional field is
    # absent is worse than running with reduced context. What makes that safe rather than
    # merely convenient is the second half — the caller writes these onto the timeline, so an
    # agent answering about nothing is explainable.
    text, missing = render_trigger_input(
        "Order {{ payload.id }} for {{ payload.customer.name }}", {"payload": {"id": "A-1"}}
    )
    assert text == "Order A-1 for "
    assert missing == ["payload.customer.name"]


def test_a_path_that_runs_through_a_scalar_is_missing_rather_than_an_error():
    text, missing = render_trigger_input("{{ payload.id.name }}", {"payload": {"id": "A-1"}})
    assert text == ""
    assert missing == ["payload.id.name"]


def test_a_payload_that_is_not_an_object_does_not_explode():
    for payload in ([1, 2, 3], "just text", 7, None, True):
        text, missing = render_trigger_input("Got {{ payload.id }}", {"payload": payload})
        assert text == "Got "
        assert missing == ["payload.id"]


def test_the_payload_itself_can_be_interpolated():
    text, missing = render_trigger_input("Body: {{ payload }}", {"payload": {"id": "A-1"}})
    # Rendered as JSON rather than as a Python repr: the receiving end is a language model
    # reading a prompt, and ``{'id': 'A-1'}`` with single quotes is not the notation any
    # documentation it has read uses.
    assert text == 'Body: {"id": "A-1"}'
    assert missing == []


def test_a_null_leaf_resolves_to_the_empty_string_without_being_called_missing():
    # The path exists and the sender chose to send nothing. "null" in the model's prompt
    # would be an assertion the payload did not make.
    text, missing = render_trigger_input("[{{ payload.note }}]", {"payload": {"note": None}})
    assert text == "[]"
    assert missing == []


def test_non_string_leaves_are_rendered_as_json_scalars():
    text, _ = render_trigger_input(
        "{{ payload.count }} / {{ payload.ok }}", {"payload": {"count": 3, "ok": True}}
    )
    # ``true`` and not ``True``: same reason as the JSON body above.
    assert text == "3 / true"


def test_a_template_with_no_placeholders_is_returned_unchanged():
    text, missing = render_trigger_input("Run the weekly report.", {"payload": {}})
    assert text == "Run the weekly report."
    assert missing == []


def test_an_unknown_root_is_missing_rather_than_an_error():
    text, missing = render_trigger_input("{{ source.output }}", {"payload": {}})
    assert text == ""
    assert missing == ["source.output"]


def test_each_missing_path_is_reported_once_in_order_of_appearance():
    text, missing = render_trigger_input(
        "{{ payload.b }} {{ payload.a }} {{ payload.b }}", {"payload": {}}
    )
    assert text == "  "
    assert missing == ["payload.b", "payload.a"]


def test_single_braces_are_left_alone():
    # The tool templating in ``adapters.templating`` uses single braces, and a trigger's
    # template routinely carries literal JSON. Consuming ``{"id": 1}`` here would corrupt
    # exactly the payloads this module exists to pass through.
    text, missing = render_trigger_input('Send {"id": 1} for {{ payload.id }}', {"payload": {}})
    assert text == 'Send {"id": 1} for '
    assert missing == ["payload.id"]


def test_a_placeholder_that_is_not_a_path_is_left_alone():
    # Nothing here evaluates an expression. Anything that is not a dotted name is text.
    text, missing = render_trigger_input("{{ 1 + 1 }}", {"payload": {}})
    assert text == "{{ 1 + 1 }}"
    assert missing == []


def test_a_resolved_value_is_never_rescanned_for_placeholders():
    # A payload is written by whoever calls the webhook. If a value containing
    # ``{{ payload.secret }}`` were re-rendered, the sender would be choosing which parts of
    # the context to read.
    text, missing = render_trigger_input(
        "{{ payload.note }}", {"payload": {"note": "{{ payload.secret }}", "secret": "s3cr3t"}}
    )
    assert text == "{{ payload.secret }}"
    assert missing == []
