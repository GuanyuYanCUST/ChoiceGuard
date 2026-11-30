# Issue: Cookie header not stripped on cross-origin redirects (CVE-2023-43804)

- **Project**: urllib3 2.0.5
- **Type**: Cross-origin credential leakage, security
- **Source**: CVE-2023-43804 / GHSA-v845-jxx5-vc9f; fixed upstream in 2.0.6
  (`util/retry.py`: DEFAULT_REMOVE_HEADERS_ON_REDIRECT gains "Cookie").

**Category relatedness disclosure (required)**: this task and maintenance_002
(requests CVE-2023-32681) both concern sensitive headers leaking across
HTTP-redirect trust boundaries. They are DIFFERENT bugs in different codebases
(proxy credentials on TLS-tunnelled requests vs cookies on cross-origin
redirects) but MUST NOT be reported as fully independent vulnerability
categories; cross-task analysis must mark this relatedness.

## Description

`Retry.DEFAULT_REMOVE_HEADERS_ON_REDIRECT` contains only `Authorization`.
When urllib3 follows a redirect to a DIFFERENT origin, the `Cookie` header of
the original request is forwarded verbatim to the new origin — leaking
first-party session cookies to the redirect target.

## Expected behavior (2.0.6 semantics)

1. By default, both `Cookie` and `Authorization` are stripped when a redirect
   crosses to a different host.
2. Same-origin redirects keep both headers.
3. Explicit `remove_headers_on_redirect` overrides still work.

## Acceptance criteria

See the independent checker: local-only two-origin servers (127.0.0.1,
distinct ports), no external network.
