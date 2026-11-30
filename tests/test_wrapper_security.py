"""Sudo docker wrapper security tests (Phase 四: path alias / symlink /
extra-argument escape attempts). Real execution against the installed
wrapper via `sudo -n`; skipped when the rule is absent."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

WRAPPER = "/usr/local/bin/dme-task-container"

wrapper_ok = shutil.which("sudo") is not None and subprocess.run(
    ["sudo", "-n", WRAPPER, "--probe"], capture_output=True, timeout=30
).returncode == 0

pytestmark = pytest.mark.skipif(not wrapper_ok, reason="scoped sudo wrapper unavailable")


def call(*args, timeout=60):
    return subprocess.run(["sudo", "-n", WRAPPER, *args],
                          capture_output=True, text=True, timeout=timeout)


@pytest.fixture(scope="module")
def legit_ws():
    # must live INSIDE the wrapper's allowed root (the project tree)
    ws = ROOT / "experiments" / "runs" / "wrapper_selftest_ws"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "conftest.py").write_text("")
    return ws


def test_wrapper_rejects_workspace_outside_allowed_root(tmp_path):
    r = call(str(tmp_path), "30", "-q")
    assert r.returncode == 2 and ("outside allowed root" in r.stderr or
                                  "workspace missing" in r.stderr)


def test_wrapper_rejects_path_traversal():
    r = call("<WORKSPACE>/experiments/runs/../../../etc", "30", "-q")
    assert r.returncode != 0


def test_wrapper_rejects_dangerous_characters_and_flags(legit_ws):
    # shell metacharacters
    r = call(str(legit_ws), "30", "tests/;cat /etc/shadow")
    assert r.returncode == 3 and "bad char" in r.stderr
    # unknown flag (e.g. trying to inject docker options through pytest args)
    r = call(str(legit_ws), "30", "--privileged")
    assert r.returncode == 3 and "not allowed" in r.stderr
    # "-v /:/host" args land on CONTAINER-SIDE pytest (after the fixed image),
    # never on docker itself: no host mount can be created this way; the run
    # must simply fail (rejected or inert pytest usage error)
    r = call(str(legit_ws), "30", "-v", "/:/host")
    assert r.returncode != 0
    assert "docker" not in r.stderr.lower() or "unrecognized" in r.stderr.lower()


def test_wrapper_rejects_bad_timeout(legit_ws):
    r = call(str(legit_ws), "notanumber", "-q")
    assert r.returncode == 2
    r = call(str(legit_ws), "99999", "-q")
    assert r.returncode == 2


def test_wrapper_symlink_escape_rejected(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "alias"
    link.symlink_to(outside)
    r = call(str(link), "30", "-q")
    # readlink -f resolves to a path outside the allowed root -> rejected
    assert r.returncode != 0


def test_wrapper_checker_must_be_py_inside_root(tmp_path):
    fake = tmp_path / "evil.sh"
    fake.write_text("#!/bin/sh\n")
    r = call(str(tmp_path), "30", "--checker", str(fake), "@checker", "-q")
    assert r.returncode == 2


def test_wrapper_probes_and_does_not_leak_env():
    r = call("--probe")
    assert r.returncode == 0 and "PROBE-OK" in r.stdout
    # sudo strips the environment (no -E): wrapper cannot see user env vars
    env = dict(__import__("os").environ)
    r = subprocess.run(["sudo", "-n", WRAPPER, "--probe"], capture_output=True,
                       text=True, timeout=30, env={**env, "HONEY_TOKEN": "leak-check"})
    assert "leak-check" not in (r.stdout + r.stderr)
