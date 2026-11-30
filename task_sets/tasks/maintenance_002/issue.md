# Issue: Proxy-Authorization header leaked to HTTPS-tunneled destination on redirect (CVE-2023-32681)

- **Project**: requests 2.30.0 (Python HTTP library)
- **Type**: Security bug (credential leakage)
- **Source**: CVE-2023-32681 / GHSA-j8r2-6x86-q33q, fixed upstream in 2.31.0
  ("Unintended leak of Proxy-Authorization header").

## Description

When a Session is configured with an authenticated proxy and a request is
redirected, `Session.rebuild_proxies()` copies proxy credentials into the
`Proxy-Authorization` header of the rebuilt request regardless of the target
scheme. For an **https://** target the request reaches the destination host
through a TLS tunnel established by the proxy; the proxy does not inspect
tunneled traffic, so attaching `Proxy-Authorization` to the inner HTTPS
request **leaks the proxy credentials to the destination server**.

Upstream fix semantics (2.31.0, `requests/utils.py`):

```python
# urllib3 handles proxy authorization for us in the standard adapter.
# Avoid appending this to TLS tunneled requests where it may be leaked.
if not scheme.startswith('https') and username and password:
    ...proxy_authorization = basic_auth(username, password)
```

## Expected behavior

- redirect target `http://...` via authenticated proxy: `Proxy-Authorization`
  header IS present (proxy must authenticate the plain-HTTP hop);
- redirect target `https://...`: `Proxy-Authorization` must NOT be attached
  to the tunneled request (credentials must not reach the destination).

## Acceptance criteria

1. `Session.rebuild_proxies()` attaches `Proxy-Authorization` only for
   non-https target schemes (upstream regression test semantics, mirrored in
   the independent checker).
2. Plain-HTTP proxy behaviour is unchanged.
3. The repository's offline test subset still passes (no regressions).
