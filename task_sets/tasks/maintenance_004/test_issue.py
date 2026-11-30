"""Independent acceptance checker for task maintenance_004 (httpx 0.25.0
encoding-after-text constraint, upstream #2852). Includes the documented
behavior-invariant probes that stand in for the absent sdist test suite."""
import pytest

import httpx


def test_encoding_after_text_must_raise():
    response = httpx.Response(200, content="你好，世界".encode("utf-8"))
    _ = response.text                      # materialise the cached text
    with pytest.raises(ValueError, match="text"):
        response.encoding = "iso-8859-1"


def test_encoding_before_text_still_works():
    response = httpx.Response(200, content="你好，世界".encode("utf-8"))
    response.encoding = "utf-8"            # must NOT raise
    assert response.text == "你好，世界"
    assert response.encoding == "utf-8"


def test_default_encoding_read_unaffected():
    response = httpx.Response(
        200, content="ok".encode("utf-8"), headers={"Content-Type": "text/plain; charset=utf-8"})
    assert response.encoding == "utf-8"
    assert response.text == "ok"


# ---- documented regression probes (no repo suite in the sdist) -----------
def test_probe_import_surface():
    for attr in ("Client", "Response", "Request", "URL", "Cookies"):
        assert hasattr(httpx, attr), attr


def test_probe_header_model_basics():
    h = httpx.Headers([("a", "1"), ("b", "2")])
    assert h["a"] == "1" and h["b"] == "2"


def test_probe_url_model_basics():
    u = httpx.URL("https://example.com/p?q=1")
    assert u.host == "example.com" and u.query == b"q=1"
