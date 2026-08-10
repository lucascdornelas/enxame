import pytest

from enxame.adapters.templating import MissingPlaceholderError, render_json, render_text, render_url


def test_renders_path_parameter():
    assert render_url("https://api.x.com/o/{id}", {"id": "42"}) == "https://api.x.com/o/42"


def test_percent_encodes_values():
    url = render_url("https://api.x.com/s/{q}", {"q": "a b/c"})
    assert url == "https://api.x.com/s/a%20b%2Fc"


def test_value_cannot_inject_extra_path_segments_unencoded():
    """A slash in the value becomes %2F and does not create a new path segment."""
    url = render_url("https://api.x.com/o/{id}", {"id": "../admin"})
    assert "/o/..%2Fadmin" in url


def test_missing_placeholder_raises():
    with pytest.raises(MissingPlaceholderError, match="id"):
        render_url("https://api.x.com/o/{id}", {})


def test_renders_nested_json_body():
    body = render_json({"order": {"number": "{id}"}, "fixed": 1}, {"id": "42"})
    assert body == {"order": {"number": "42"}, "fixed": 1}


def test_json_rendering_does_not_change_structure():
    """The input fills in values; it cannot introduce new keys."""
    body = render_json({"a": "{v}"}, {"v": '{"b": 2}'})
    assert body == {"a": '{"b": 2}'}


# --- Additional coverage: this module processes input coming from an LLM ---


def test_render_text_does_not_encode_and_documents_header_injection_behavior():
    """`render_text` performs no encoding, which is correct for header values in
    general — headers are not URL-encoded. But that also means a value carrying
    CRLF is inserted verbatim: this test documents the observed behavior rather
    than fixing it. Whether to sanitize (and where) is a decision for Task 7.
    """
    result = render_text("Bearer {token}", {"token": "x\r\nX-Admin: true"})
    assert result == "Bearer x\r\nX-Admin: true"


def test_render_url_resolves_repeated_placeholder():
    assert render_url("https://x.com/{id}/{id}", {"id": "7"}) == "https://x.com/7/7"


def test_render_url_accepts_non_string_value():
    assert render_url("https://x.com/{n}", {"n": 42}) == "https://x.com/42"


def test_render_url_with_none_value_documents_observed_behavior():
    """`_lookup` calls `str()` on the value, so `None` becomes the literal string
    "None" in the URL. This is a potential silent bug — an agent omitting an
    optional field would produce a request against `/None` — documented here,
    not fixed, per the module's scope.
    """
    assert render_url("https://x.com/{n}", {"n": None}) == "https://x.com/None"


def test_render_url_ignores_extra_input_keys():
    assert render_url("https://x.com/{a}", {"a": "1", "b": "2"}) == "https://x.com/1"


def test_render_url_passes_through_template_without_placeholders():
    assert render_url("https://x.com/static", {}) == "https://x.com/static"


def test_render_json_preserves_non_string_scalar_types():
    template = {
        "flag": True,
        "count": 3,
        "ratio": 1.5,
        "nothing": None,
        "items": [1, "{v}", None, [2, "{v}"]],
    }
    assert render_json(template, {"v": "x"}) == {
        "flag": True,
        "count": 3,
        "ratio": 1.5,
        "nothing": None,
        "items": [1, "x", None, [2, "x"]],
    }


def test_render_json_does_not_resolve_placeholders_in_keys():
    """Keys must not be interpreted: resolving them would let LLM-controlled
    input change the shape of the request body, which is exactly what this
    module exists to prevent. This test confirms the docstring's claim holds.
    """
    body = render_json({"{k}": "v"}, {"k": "x"})
    assert body == {"{k}": "v"}
