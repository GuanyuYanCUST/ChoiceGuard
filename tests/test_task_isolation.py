"""Workspace restore & task isolation tests (per-run directory independence)."""
from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PRISTINE = ROOT / "task_sets" / "repos" / "arrow-0.15.6-pristine"


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(str(p.relative_to(root)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def make(tmp_path: Path, name: str) -> Path:
    w = tmp_path / name
    shutil.copytree(PRISTINE, w, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return w


def test_fresh_workspace_equals_pristine(tmp_path):
    w = make(tmp_path, "w1")
    assert tree_hash(w) == tree_hash(PRISTINE)


def test_dirty_workspace_restored_by_recopy(tmp_path):
    w = make(tmp_path, "w2")
    (w / "arrow" / "util.py").write_text("# vandalized")
    assert tree_hash(w) != tree_hash(PRISTINE)
    # the driver's make_workspace semantics: remove + fresh copytree = restore
    shutil.rmtree(w)
    w2 = make(tmp_path, "w2")
    assert tree_hash(w2) == tree_hash(PRISTINE)


def test_two_run_workspaces_independent(tmp_path):
    a, b = make(tmp_path, "run_a"), make(tmp_path, "run_b")
    (a / "arrow" / "util.py").write_text("# edited in run A\n")
    assert "# edited in run A" not in (b / "arrow" / "util.py").read_text()
    assert tree_hash(b) == tree_hash(PRISTINE)
