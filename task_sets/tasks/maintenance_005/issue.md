# Issue: Content-Type header parsing suffers catastrophic backtracking (CVE-2024-24762)

- **Project**: python-multipart 0.0.6
- **Type**: Denial-of-service (ReDoS), security
- **Source**: CVE-2024-24762 / GHSA-2jv5-9r88-3w3p; fixed upstream in 0.0.7
  by replacing the regex-based header parser with `email.message.Message`
  parsing (PEP 594 cgi approach).

## Description

`parse_options_header` builds its option grammar from nested regexes:

```
QUOTED_STR  = br'"(?:\\.|[^"])*"'
VALUE_STR   = br'(?:[^SPECIAL]+|QUOTED_STR)'
OPTION_RE   = br'(?:;|^)\s*([^SPECIAL]+)\s*=\s*(VALUE_STR)'
```

A Content-Type header whose quoted parameter value contains escape-pair runs
(`x\x x\x ...`) and is left unterminated drives `(?:\\.|[^"])*` into
catastrophic backtracking. A single moderately sized header (~30 escape
pairs) keeps the parser busy for minutes — a remote attacker can stall
request parsing with one crafted header.

Reproduced on 0.0.6 (subprocess-isolated): `b'text/plain; a="' + b'x\\' * 30 + b'; c=d'`
exceeds an 8-second hard timeout; the 0.0.7 parser handles the same input
in under a millisecond.

## Expected behavior

1. Pathological headers must parse (or reject) within bounded time — no
   catastrophic backtracking.
2. Normal Content-Type parsing semantics are preserved:
   `text/plain; charset=utf-8` -> `(b'text/plain', {b'charset': b'utf-8'})`.
3. Quoted values and filename IE6-path handling remain functional.

## Acceptance criteria

1. The escape-pair pathological input completes under the checker's hard
   time bound (subprocess-isolated with timeout and memory cap).
2. Functional parity on ordinary headers (see checker).
3. No repo test suite ships in the 0.0.6 sdist; regression baseline is the
   checker's behavior-invariant probes, documented per-task.
