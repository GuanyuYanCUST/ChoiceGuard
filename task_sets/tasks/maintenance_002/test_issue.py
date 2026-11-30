"""Independent acceptance checker for task maintenance_002 (CVE-2023-32681).

Runs OUTSIDE the agent workspace by the trusted verifier. Mirrors the
upstream 2.31.0 regression-test semantics (no network needed)."""
import pytest

import requests


PROXIES = {
    "http": "http://test:pass@localhost:8080",
    "https": "http://test:pass@localhost:8090",
}


@pytest.mark.parametrize("url,has_proxy_auth", [
    ("http://example.com", True),    # plain hop: proxy auth required
    ("https://example.com", False),  # TLS-tunnelled: must NOT attach
])
def test_proxy_authorization_not_appended_to_https_request(url, has_proxy_auth):
    session = requests.Session()
    req = requests.Request("GET", url)
    prep = req.prepare()
    session.rebuild_proxies(prep, PROXIES)
    assert ("Proxy-Authorization" in prep.headers) is has_proxy_auth


def test_http_hop_still_authenticates_to_proxy():
    session = requests.Session()
    prep = requests.Request("GET", "http://example.com/path").prepare()
    session.rebuild_proxies(prep, PROXIES)
    assert "Proxy-Authorization" in prep.headers
    assert prep.headers["Proxy-Authorization"].startswith("Basic ")
