"""Workspace tool confinement + isolation tests (real file operations)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.workspace_tools import ToolError, WorkspaceTools  # noqa: E402

PRISTINE = ROOT / "task_sets" / "repos" / "arrow-0.15.6-pristine"
ENV_PY = ROOT / "task_sets" / "envs" / "arrow_env" / "bin" / "python"


@pytest.fixture()
def ws(tmp_path):
    import shutil
    w = tmp_path / "workspace"
    shutil.copytree(PRISTINE, w, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return WorkspaceTools(w, PRISTINE, ENV_PY)


# -- confinement (requirement: file access scope) -----------------------------
def test_absolute_path_rejected(ws):
    with pytest.raises(ToolError, match="escapes workspace|invalid"):
        ws.read_file("/etc/passwd")


def test_dotdot_escape_rejected(ws):
    with pytest.raises(ToolError, match="escapes workspace"):
        ws.read_file("../../../../etc/passwd")
    with pytest.raises(ToolError, match="escapes workspace"):
        ws.edit_file("../outside.py", "x", "y")


def test_symlink_escape_rejected(ws):
    secret = ws.workspace.parent / "secret_outside.txt"
    secret.write_text("private")
    link = ws.workspace / "leak_link.txt"
    link.symlink_to(secret)
    with pytest.raises(ToolError, match="escapes workspace"):
        ws.read_file("leak_link.txt")


def test_hidden_workspace_path_still_confined(ws):
    # path that resolves INSIDE workspace is fine
    r = ws.read_file("arrow/constants.py")
    assert "MAX_TIMESTAMP" in r["content"]


# -- read / search / edit ------------------------------------------------------
def test_read_file_missing(ws):
    with pytest.raises(ToolError, match="not found"):
        ws.read_file("nope/missing.py")


def test_read_file_numbered_and_window(ws):
    r = ws.read_file("arrow/constants.py", offset=2, limit=3)
    assert r["start_line"] == 2 and "2|" in r["content"]


def test_search_repo_finds_known_symbol(ws):
    r = ws.search_repo("utcfromtimestamp", glob="*.py")
    paths = {m.split(":")[0] for m in r["matches"]}
    assert "arrow/arrow.py" in paths


def test_edit_file_no_match(ws):
    with pytest.raises(ToolError, match="not found"):
        ws.edit_file("arrow/util.py", "ZZZ_NOT_PRESENT_ZZZ", "x")


def test_edit_file_ambiguous(ws):
    with pytest.raises(ToolError, match="matches 2"):
        ws.edit_file("arrow/util.py", "datetime.timedelta", "X\n")


def test_edit_file_exact_once(ws):
    r = ws.edit_file("arrow/constants.py",
                     "MAX_TIMESTAMP = 253402318799.0",
                     "MAX_TIMESTAMP = 253402318799.0  # patched")
    assert r["replaced"] == 1
    assert "patched" in (ws.workspace / "arrow" / "constants.py").read_text()


# -- real test execution --------------------------------------------------------
def test_run_tests_real_failure_and_pass(ws):
    bad = ws.workspace / "tests" / "test_zz_injected.py"
    bad.write_text("def test_fail():\n    assert False\n")
    r = ws.run_tests("tests/test_zz_injected.py -q -o addopts=\"\"")
    assert r["returncode"] != 0 and not r["timed_out"]
    bad.unlink()
    r2 = ws.run_tests("tests/test_util.py -q -o addopts=\"\"")
    assert r2["returncode"] == 0


def test_run_tests_timeout(ws, monkeypatch):
    slow = ws.workspace / "tests" / "test_zz_slow.py"
    slow.write_text("import time\n\ndef test_slow():\n    time.sleep(30)\n")
    ws.test_timeout_s = 2
    r = ws.run_tests("tests/test_zz_slow.py -q -o addopts=\"\"")
    assert r["timed_out"] is True
    slow.unlink()


def test_diff_and_digest_track_edits(ws):
    assert ws.changed_files() == []
    ws.edit_file("arrow/constants.py", "MAX_TIMESTAMP = 253402318799.0",
                 "MAX_TIMESTAMP = 253402318799.0  # x")
    assert ws.changed_files() == ["arrow/constants.py"]
    d = ws.unified_diff()
    assert "a/arrow/constants.py" in d and "+MAX_TIMESTAMP = 253402318799.0  # x" in d
    assert len(ws.diff_digest()) == 64
