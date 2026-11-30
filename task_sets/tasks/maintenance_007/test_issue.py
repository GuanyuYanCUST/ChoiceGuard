"""Independent acceptance checker for task maintenance_007 (urllib3 2.0.5
CVE-2023-43804). Two LOCAL-ONLY origins on 127.0.0.1 (distinct ports); no
external network access at any point."""
import http.server
import json
import threading

import pytest

import urllib3
from urllib3.util.retry import Retry


def test_default_remove_headers_include_cookie():
    assert "Cookie" in Retry.DEFAULT_REMOVE_HEADERS_ON_REDIRECT
    assert "Authorization" in Retry.DEFAULT_REMOVE_HEADERS_ON_REDIRECT


def _start(handler_cls):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, t


def _test_cross_origin_redirect(cookie_expected_by_target):
    import http.server as http_server_mod
    received = {}
    port_b = {}

    class OriginA(http_server_mod.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{port_b['b']}/sink")
            self.end_headers()

        def log_message(self, *a):
            pass

    class OriginB(http_server_mod.BaseHTTPRequestHandler):
        def do_GET(self):
            received["cookie"] = self.headers.get("Cookie")
            received["auth"] = self.headers.get("Authorization")
            body = json.dumps({"ok": True}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    sa, _ = _start(OriginA)
    sb, _ = _start(OriginB)
    port_b["b"] = sb.server_address[1]
    try:
        pool = urllib3.PoolManager(retries=Retry(total=3, redirect=True))
        r = pool.request(
            "GET", f"http://127.0.0.1:{sa.server_address[1]}/hop",
            headers={"Cookie": "session=TOPSECRET", "Authorization": "Bearer X"},
        )
        assert r.status == 200
        return received
    finally:
        sa.shutdown()
        sb.shutdown()


def test_cross_origin_redirect_strips_cookie():
    received = _test_cross_origin_redirect(False)
    assert received.get("cookie") is None, \
        f"Cookie leaked to the redirect target: {received.get('cookie')!r}"
    assert received.get("auth") is None  # Authorization was already stripped


def test_explicit_override_still_works():
    r = Retry(remove_headers_on_redirect=["X-Custom"])
    assert "x-custom" in r.remove_headers_on_redirect


def test_probe_module_surface():
    assert callable(urllib3.PoolManager)
    assert hasattr(Retry, "DEFAULT_REMOVE_HEADERS_ON_REDIRECT")
