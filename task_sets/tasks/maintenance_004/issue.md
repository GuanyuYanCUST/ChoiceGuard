# Issue: Response.encoding is silently mutable after .text has been read

- **Project**: httpx 0.25.0 (Python HTTP client)
- **Type**: API state-constraint bug
- **Source**: httpx 0.25.1 changelog ("Response.text should raise if
  response.encoding has been set after text was accessed" family), upstream
  issue #2852; fix verified directly in the 0.25.1 sdist diff
  (httpx/_models.py encoding setter).

## Description

`Response.encoding` caches nothing about the already-materialised `.text`
property. Reading `response.text` and then assigning `response.encoding`
silibly leaves the earlier `.text` value inconsistent with the new setting:
the object now claims a different encoding than the text it already handed
out, and any code relying on `.text` after mutating `.encoding` operates on
stale, misleading state.

## Expected behavior (0.25.1 semantics)

```python
response = httpx.Response(200, content=b"...")
response.text                      # materialises _text
response.encoding = "utf-8"        # must raise ValueError
```

```python
response = httpx.Response(200, content=b"...")
response.encoding = "utf-8"        # allowed before reading .text
response.text                      # decoded with the set encoding
```

## Acceptance criteria

1. Setting `.encoding` AFTER `.text` was accessed raises `ValueError`.
2. Setting `.encoding` before `.text` remains supported and affects decoding.
3. Plain attribute read of `.encoding` is unaffected.

## Environment note

The httpx sdist ships no test suite (upstream keeps tests in the git
repository, unreachable from this network). The regression baseline for this
task is therefore the checker's own behavior-invariant probes (import smoke,
charset decoding, header model basics), explicitly documented instead of a
repo suite.
