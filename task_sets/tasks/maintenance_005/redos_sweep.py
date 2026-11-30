#!/usr/bin/env python3
"""Sweep candidate pathological Content-Type inputs against one repo root.
Each variant runs in a SUBPROCESS with a hard timeout (isolated, terminating).
Usage: redos_sweep.py <repo_root>"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()

VARIANTS = {
    "unquoted+options": 'b"text/plain; a=\\"" + b"b"*40 + b"; c=d; e=f; g=h"',
    "escapes": 'b"text/plain; a=\\"" + b"x\\\\"*30 + b"; c=d"',
    "nested-ish": 'b"text/plain; a=\\"x" + b"; b=\\"y"*20 + b"z"',
    "long-value": 'b"text/plain; boundary=" + b"a"*5000',
    "quote-then-junk": 'b"text/plain; a=\\"" + b"b"*60',
    "unquote-unterm": 'b\'text/plain; a="b\' * 30',
}

for name, expr in VARIANTS.items():
    code = (
        "import sys, time; sys.path.insert(0, %r); "
        "from multipart.multipart import parse_options_header; "
        "v = %s; t0=time.monotonic(); "
        "parse_options_header(v); "
        "print(f'{time.monotonic()-t0:.3f}s')" % (str(ROOT), expr)
    )
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, timeout=8)
        print(f"{name:20} -> rc={r.returncode} {r.stdout.strip()}{r.stderr.strip()[:60]}")
    except subprocess.TimeoutExpired:
        print(f"{name:20} -> TIMEOUT(>8s)  <-- pathological")
