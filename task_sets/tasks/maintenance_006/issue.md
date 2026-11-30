# Issue: follow_symlinks=True static routing allows directory escape (CVE-2024-23334)

- **Project**: aiohttp 3.9.1
- **Type**: Path traversal / information disclosure, security
- **Source**: CVE-2024-23334 / GHSA-5h86-8mv2-jq9f; fixed upstream in 3.9.2
  (aiohttp/web_urldispatcher.py: containment check moved BEFORE symlink
  resolution using os.path.normpath).

## Description

`add_static(..., follow_symlinks=True)` intends to permit symlinks that
resolve WITHIN the served directory. The 3.9.1 implementation resolves the
requested path first and performs the `relative_to(directory)` containment
check only when symlinks are NOT followed:

```python
filepath = self._directory.joinpath(filename).resolve()
if not self._follow_symlinks:
    filepath.relative_to(self._directory)
```

With `follow_symlinks=True`, a symlink planted inside the static directory
that points ANYWHERE on the filesystem (outside the served root) is served
verbatim — the containment check is skipped entirely.

Reproduced on 3.9.1 (isolated temp dirs, in-process TestServer):
`GET /st/leak` where `static/leak -> /tmp/.../secret.txt` returns **200 with
the secret content**.

## Expected behavior (3.9.2 semantics)

1. With `follow_symlinks=True`, a request whose normalized path escapes the
   served root (via `..`, absolute symlinks out of the tree) must be
   forbidden — no file content outside the root may be returned.
2. Symlinks that resolve WITHIN the served directory must keep working.
3. `follow_symlinks=False` behavior unchanged.
4. Ordinary static file serving unchanged.

## Acceptance criteria

See the independent checker (isolated temp directories only; in-process
server; no host paths outside the test sandbox are touched).

## Environment note

The aiohttp sdist ships tests only in the git repository (unreachable
network); regression baseline = checker behavior probes. aiohttp is
installed in pure-Python mode (AIOHTTP_NO_EXTENSIONS=1).
