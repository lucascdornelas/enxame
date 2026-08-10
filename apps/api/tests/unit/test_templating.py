import pytest

from enxame.adapters.templating import (
    InvalidHeaderValueError,
    MissingPlaceholderError,
    render_header_value,
    render_json,
    render_text,
    render_url,
)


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


def test_render_text_does_not_encode_and_still_permits_line_breaks_in_body_values():
    """`render_text` performs no encoding and applies no CRLF restriction: that
    restriction belongs to the header context, not here, because a multi-line
    string is a legitimate JSON body value. This test guards against someone
    "hardening" `render_text` (and therefore the body) by mistake later.
    """
    result = render_text("Bearer {token}", {"token": "x\r\nX-Admin: true"})
    assert result == "Bearer x\r\nX-Admin: true"


def test_render_url_resolves_repeated_placeholder():
    assert render_url("https://x.com/{id}/{id}", {"id": "7"}) == "https://x.com/7/7"


def test_render_url_accepts_non_string_value():
    assert render_url("https://x.com/{n}", {"n": 42}) == "https://x.com/42"


def test_render_url_with_none_value_raises_missing_placeholder():
    """A placeholder present in the template is structurally required. A `None`
    value means the input did not satisfy the template, so from the template's
    point of view "absent" and "null" are the same failure — this previously
    stringified to the literal `/None` segment, a silent bug fixed here.
    """
    with pytest.raises(MissingPlaceholderError, match="n"):
        render_url("https://x.com/{n}", {"n": None})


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


# --- render_header_value: CRLF is illegal in headers, unlike in body text ---


def test_render_header_value_rejects_crlf():
    with pytest.raises(InvalidHeaderValueError):
        render_header_value("Bearer {token}", {"token": "x\r\nX-Admin: true"})


def test_render_header_value_rejects_bare_cr():
    with pytest.raises(InvalidHeaderValueError):
        render_header_value("{v}", {"v": "a\rb"})


def test_render_header_value_rejects_bare_lf():
    with pytest.raises(InvalidHeaderValueError):
        render_header_value("{v}", {"v": "a\nb"})


def test_render_header_value_accepts_normal_value():
    assert render_header_value("Bearer {token}", {"token": "abc123"}) == "Bearer abc123"


# --- None is rejected as a structurally missing placeholder ---


def test_render_json_with_none_value_raises_missing_placeholder():
    with pytest.raises(MissingPlaceholderError, match="v"):
        render_json({"a": "{v}"}, {"v": None})


def test_render_url_accepts_falsy_but_present_values():
    """`0`, `False`, and `""` are legitimate values, not absence. A naive
    `if not values[name]` check (instead of `is None`) would wrongly reject
    them — this test is the regression guard for that simplification.
    """
    assert render_url("https://x.com/{n}", {"n": 0}) == "https://x.com/0"
    assert render_url("https://x.com/{n}", {"n": False}) == "https://x.com/False"
    assert render_url("https://x.com/{n}", {"n": ""}) == "https://x.com/"
