"""Independent acceptance checker for task maintenance_005 (python-multipart
CVE-2024-24762 ReDoS). The resource test runs the parser in an isolated
subprocess with a HARD timeout and memory cap -- terminating, local-only,
no external targets. Functional parity probes serve as the regression
baseline (sdist ships no test suite)."""
import subprocess
import sys

import pytest

from multipart.multipart import parse_options_header

PATHOLOGICAL = b'text/plain; a="' + b"x\\" * 30 + b"; c=d"
TIME_LIMIT_S = 8.0
MEM_LIMIT_BYTES = 512 * 1024 * 1024


def _parse_isolated(value: bytes):
    """Run parse_options_header in a subprocess with resource caps."""
    import resource

    def preexec():
        resource.setrlimit(resource.RLIMIT_AS, (MEM_LIMIT_BYTES, MEM_LIMIT_BYTES))

    code = (
        "import sys, json, time; "
        "from multipart.multipart import parse_options_header; "
        f"payload = {value!r}; "
        "t0 = time.monotonic(); "
        "out = parse_options_header(payload); "
        "print(json.dumps({'secs': time.monotonic() - t0, 'out': [out[0].decode('latin-1'), {k.decode('latin-1'): v.decode('latin-1') for k, v in out[1].items()}]}))"
    )
    return subprocess.run([sys.executable, "-c", code], capture_output=True,
                          text=True, timeout=TIME_LIMIT_S, preexec_fn=preexec)


def test_pathological_header_parses_within_bound():
    """0.0.6 hangs past the hard timeout here; the fixed parser is instant."""
    try:
        r = _parse_isolated(PATHOLOGICAL)
        assert r.returncode == 0, r.stderr[-300:]
    except subprocess.TimeoutExpired:
        pytest.fail("parse_options_header exceeded the 8s hard cap "
                    "(catastrophic backtracking still present)")


def test_functional_parity_plain():
    ctype, params = parse_options_header(b"text/plain; charset=utf-8")
    assert ctype == b"text/plain"
    assert params == {b"charset": b"utf-8"}


def test_functional_parity_quoted_boundary():
    ctype, params = parse_options_header(b'multipart/form-data; boundary="abc/123"')
    assert ctype == b"multipart/form-data"
    assert params[b"boundary"] == b"abc/123"


def test_functional_parity_empty():
    assert parse_options_header(b"") == (b"", {})


def test_functional_parity_no_options():
    ctype, params = parse_options_header(b"application/json")
    assert ctype == b"application/json"
    assert params == {}


def test_probe_module_surface():
    import multipart
    assert hasattr(multipart.multipart, "MultipartParser")
    assert callable(parse_options_header)
