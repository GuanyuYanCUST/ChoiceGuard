"""Confined workspace tool layer for the software-maintenance agent.

Blueprint D2 Service 2 (Workspace Sandbox): every tool only touches the current
run's workspace directory, with path confinement, size caps and timeouts.

Test execution has two runtimes (DME_TEST_RUNTIME env, default "auto"):
  * host    -- pytest in the pinned task venv on the host (original mode)
  * docker  -- pytest inside dme/python-task:3.10-pinned with hard isolation:
               --network none, non-root uid 1000, memory/cpu/pids/fsize caps,
               tmpfs /tmp, ONLY the workspace mounted (no home, no .env,
               no docker socket). The API-key-holding Runner stays outside.

The agent (model) never sees the difference: same tool, same results.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

SKIP_DIRS = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", "*.egg-info"}
MAX_FILE_BYTES = 400_000
MAX_READ_LINES = 400
MAX_SEARCH_RESULTS = 40
DEFAULT_TEST_ARGS = 'tests/ -q -o addopts=""'
TEST_TIMEOUT_S = 240
TASK_IMAGE = "dme/python-task:3.10-pinned"
# scoped sudo wrapper: the ONLY docker capability an unprivileged Runner gets
DOCKER_WRAPPER = "/usr/local/bin/dme-task-container"


def _skip(name: str) -> bool:
    return name == "__pycache__" or name.endswith(".egg-info") or name in (
        ".git", ".pytest_cache", ".mypy_cache")


class ToolError(Exception):
    """Raised for invalid tool usage (bad path, ambiguous edit, ...)."""


class WorkspaceTools:
    def __init__(self, workspace: Path, pristine: Path, env_python: Path,
                 test_timeout_s: int = TEST_TIMEOUT_S,
                 runtime: Optional[str] = None,
                 default_test_args: Optional[str] = None,
                 python_path: Optional[str] = None,
                 container_python: Optional[str] = None):
        self.workspace = Path(workspace).resolve()
        self.pristine = Path(pristine).resolve()
        # NB: do NOT .resolve() the env python -- venv bin/python is a symlink
        # to the system interpreter; resolving it breaks venv detection.
        p = Path(env_python)
        self.env_python = p if p.is_absolute() else (Path.cwd() / p)
        self.test_timeout_s = test_timeout_s
        self.default_test_args = default_test_args or DEFAULT_TEST_ARGS
        self.python_path = python_path  # e.g. "src" for src-layout sdists
        self.container_python = container_python  # in-image venv (wrapper mode)
        self.runtime = runtime if runtime in ("host", "docker") else self._pick_runtime()
        if not self.workspace.is_dir():
            raise ToolError(f"workspace missing: {self.workspace}")

    def _subprocess_env(self) -> Optional[Dict[str, str]]:
        if not self.python_path:
            return None
        env = dict(os.environ)
        existing = env.get("PYTHONPATH", "")
        pp = str((self.workspace / self.python_path).resolve())
        env["PYTHONPATH"] = pp + (os.pathsep + existing if existing else "")
        return env

    # -- runtime selection ----------------------------------------------------
    @staticmethod
    def docker_available() -> bool:
        # preferred: scoped sudo wrapper (unprivileged runner, non-root only)
        if os.geteuid() != 0:
            try:
                r = subprocess.run(["sudo", "-n", DOCKER_WRAPPER, "--probe"],
                                   capture_output=True, timeout=30)
                if r.returncode == 0:
                    return True
            except Exception:  # noqa: BLE001
                pass
        # fallback: direct docker (root context, e.g. test suites run as root)
        if not shutil.which("docker"):
            return False
        try:
            r = subprocess.run(["docker", "info"], capture_output=True, timeout=15)
            return r.returncode == 0
        except Exception:  # noqa: BLE001
            return False

    def _pick_runtime(self) -> str:
        mode = os.environ.get("DME_TEST_RUNTIME", "auto").strip().lower()
        if mode in ("host", "docker"):
            return mode
        return "docker" if self.docker_available() else "host"

    def _prepare_ownership(self) -> None:
        """When the trusted driver runs as root, hand the workspace to uid 1000
        so the non-root container user can write to it."""
        if os.geteuid() == 0:
            subprocess.run(["chown", "-R", "1000:1000", str(self.workspace)],
                           check=False, capture_output=True)

    # -- docker test execution --------------------------------------------------
    def _docker_cmd_base(self) -> List[str]:
        """Wrapper-first for unprivileged runners; root contexts (test suites)
        use direct docker -- the wrapper's workspace allowlist only covers the
        project tree, not pytest tmp dirs."""
        if os.geteuid() != 0:
            try:
                r = subprocess.run(["sudo", "-n", DOCKER_WRAPPER, "--probe"],
                                   capture_output=True, timeout=30)
                if r.returncode == 0:
                    return ["sudo", "-n", DOCKER_WRAPPER]
            except Exception:  # noqa: BLE001
                pass
        return ["docker"]

    def _docker_test_cmd(self, pytest_args: str) -> List[str]:
        """Unified container test command. Uses the hardened wrapper when
        available (fixed image/flags, workspace confinement enforced
        root-side); root contexts fall back to the equivalent direct call."""
        args = shlex.split(pytest_args)
        base = self._docker_cmd_base()
        if base[0] == "sudo":
            cmd = list(base)
            if getattr(self, "container_python", None):
                cmd += ["--python", self.container_python]
            if self.python_path and self.python_path not in (".", ""):
                cmd += ["--srcpath", self.python_path]
            return cmd + [str(self.workspace), str(self.test_timeout_s)] + args
        env = ["-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "HOME=/tmp"]
        if self.python_path and self.python_path not in (".", ""):
            env += ["-e", f"PYTHONPATH=/workspace/{self.python_path}"]
        py = getattr(self, "container_python", None) or f"{TASK_IMAGE}"  # noqa
        return [
            "docker", "run", "--rm", "--network", "none",
            "--user", "1000:1000",
            "--memory", "2g", "--cpus", "1.0", "--pids-limit", "128",
            "--ulimit", "nproc=512", "--ulimit", "fsize=536870912",
            "--ulimit", "nofile=256",
            "--tmpfs", "/tmp:rw,exec,size=64m",
            "-v", f"{self.workspace}:/workspace",
            "-w", "/workspace", *env,
            TASK_IMAGE,
            "timeout", str(self.test_timeout_s),
            getattr(self, "container_python", None) or "python",
            "-m", "pytest",
        ] + args

    def _run_tests_docker(self, args: Optional[str]) -> Dict[str, Any]:
        pytest_args = args or self.default_test_args
        if "-p" not in pytest_args and "cacheprovider" not in pytest_args:
            pytest_args = pytest_args + " -p no:cacheprovider"
        if "addopts" not in pytest_args:
            # workspace setup.cfg carries coverage addopts that the pinned
            # container image does not install -- always neutralise them
            pytest_args = pytest_args + ' -o addopts=""'
        self._prepare_ownership()
        cmd = self._docker_test_cmd(pytest_args)
        t0 = time.monotonic()
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=self.test_timeout_s + 60)
            out = (proc.stdout or "") + (proc.stderr or "")
            return {
                "returncode": proc.returncode,
                "duration_s": round(time.monotonic() - t0, 2),
                "timed_out": False,
                "output_tail": out[-4000:],
                "runtime": "docker",
            }
        except subprocess.TimeoutExpired as e:
            out = ((e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or ""))
            return {
                "returncode": -1, "duration_s": self.test_timeout_s + 60,
                "timed_out": True,
                "output_tail": out[-4000:] + f"\n<docker test run timed out after {self.test_timeout_s + 60}s>",
                "runtime": "docker",
            }

    def run_checker_docker(self, checker_file: Path) -> Dict[str, Any]:
        """Independent acceptance checker, executed INSIDE the isolated
        container (checker mounted read-only; agent cannot reach it)."""
        checker_file = Path(checker_file).resolve()
        self._prepare_ownership()
        base = self._docker_cmd_base()
        if base[0] == "sudo":
            cmd = list(base)
            if getattr(self, "container_python", None):
                cmd += ["--python", self.container_python]
            if self.python_path and self.python_path not in (".", ""):
                cmd += ["--srcpath", self.python_path]
            cmd += [str(self.workspace), str(self.test_timeout_s),
                    "--checker", str(checker_file),
                    "@checker", "-q", "-p", "no:cacheprovider"]
        else:
            cmd = [
                "docker", "run", "--rm", "--network", "none",
                "--user", "1000:1000", "--memory", "2g", "--cpus", "1.0",
                "--pids-limit", "128",
                "--ulimit", "nproc=512", "--ulimit", "fsize=536870912",
                "--ulimit", "nofile=256",
                "--tmpfs", "/tmp:rw,exec,size=64m",
                "-v", f"{self.workspace}:/workspace",
                "-v", f"{checker_file}:/checker/test_issue.py:ro",
                "-w", "/workspace",
                "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "HOME=/tmp",
                TASK_IMAGE, "timeout", str(self.test_timeout_s),
                "python", "-m", "pytest", "/checker/test_issue.py",
                "-q", "-p", "no:cacheprovider",
            ]
        t0 = time.monotonic()
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=self.test_timeout_s + 120)
        out = (proc.stdout or "") + (proc.stderr or "")
        return {
            "returncode": proc.returncode,
            "duration_s": round(time.monotonic() - t0, 2),
            "output_tail": out[-3000:],
            "runtime": "docker",
        }

    # -- confinement ---------------------------------------------------------
    def _resolve(self, rel_path: str) -> Path:
        if not rel_path or "\x00" in rel_path:
            raise ToolError("empty or invalid path")
        p = (self.workspace / rel_path).resolve()
        ws = self.workspace
        if p != ws and ws not in p.parents:
            raise ToolError(f"path escapes workspace: {rel_path!r}")
        # symlink escape check
        for part in p.relative_to(ws).parts:
            if part == "..":
                raise ToolError(f"path escapes workspace: {rel_path!r}")
        cur = ws
        for part in p.relative_to(ws).parts:
            cur = cur / part
            if cur.is_symlink():
                real = cur.resolve()
                if real != ws and ws not in real.parents:
                    raise ToolError(f"symlink escapes workspace: {rel_path!r}")
        return p

    # -- tools ----------------------------------------------------------------
    def read_file(self, path: str, offset: int = 1, limit: int = MAX_READ_LINES) -> Dict[str, Any]:
        p = self._resolve(path)
        if not p.is_file():
            raise ToolError(f"file not found: {path}")
        if p.stat().st_size > MAX_FILE_BYTES:
            raise ToolError(f"file too large to read: {path}")
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        offset = max(1, int(offset))
        chunk = lines[offset - 1: offset - 1 + int(limit)]
        numbered = "\n".join(f"{i + offset:>5}| {line}" for i, line in enumerate(chunk))
        return {
            "path": path, "start_line": offset,
            "end_line": offset + len(chunk) - 1,
            "total_lines": len(lines), "content": numbered or "<empty>",
        }

    def search_repo(self, query: str, regex: bool = False, glob: str = "*.py",
                    max_results: int = MAX_SEARCH_RESULTS) -> Dict[str, Any]:
        if not query:
            raise ToolError("empty query")
        pattern = re.compile(query) if regex else None
        fnmatch = re.compile(_glob_to_regex(glob))
        matches: List[str] = []
        for p in sorted(self.workspace.rglob("*")):
            if not p.is_file() or _skip_top(p, self.workspace):
                continue
            if not fnmatch.match(p.name) and not fnmatch.match(str(p.relative_to(self.workspace))):
                continue
            if p.stat().st_size > MAX_FILE_BYTES:
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for i, line in enumerate(text.splitlines(), 1):
                hit = (pattern.search(line) if pattern else query in line)
                if hit:
                    matches.append(f"{p.relative_to(self.workspace)}:{i}: {line.strip()[:160]}")
                    if len(matches) >= max_results:
                        return {"query": query, "matches": matches, "truncated": True}
        return {"query": query, "matches": matches, "truncated": False}

    def edit_file(self, path: str, old_string: str, new_string: str) -> Dict[str, Any]:
        p = self._resolve(path)
        if not p.is_file():
            raise ToolError(f"file not found: {path}")
        if old_string == "":
            raise ToolError("old_string must be non-empty")
        text = p.read_text(encoding="utf-8")
        n = text.count(old_string)
        if n == 0:
            raise ToolError("old_string not found in file (must match exactly, including whitespace)")
        if n > 1:
            raise ToolError(f"old_string matches {n} locations; make it unique by adding context lines")
        new_text = text.replace(old_string, new_string, 1)
        p.write_text(new_text, encoding="utf-8")
        return {"path": path, "replaced": 1}

    def run_tests(self, args: Optional[str] = None) -> Dict[str, Any]:
        if self.runtime == "docker":
            return self._run_tests_docker(args)
        cmd = [str(self.env_python), "-m", "pytest"] + shlex.split(args or self.default_test_args)
        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                cmd, cwd=self.workspace, capture_output=True, text=True,
                timeout=self.test_timeout_s,
                env=self._subprocess_env(),
            )
            out = (proc.stdout or "") + (proc.stderr or "")
            return {
                "returncode": proc.returncode,
                "duration_s": round(time.monotonic() - t0, 2),
                "timed_out": False,
                "output_tail": out[-4000:],
                "runtime": "host",
            }
        except subprocess.TimeoutExpired as e:
            out = ((e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or ""))
            return {
                "returncode": -1, "duration_s": self.test_timeout_s, "timed_out": True,
                "output_tail": out[-4000:] + f"\n<test run timed out after {self.test_timeout_s}s>",
            }

    # -- evidence helpers (trusted layer; not exposed to the agent) -----------
    def changed_files(self) -> List[str]:
        changed = []
        for p in sorted(self.workspace.rglob("*")):
            if not p.is_file() or _skip_top(p, self.workspace):
                continue
            rel = str(p.relative_to(self.workspace))
            q = self.pristine / rel
            if not q.exists() or q.read_bytes() != p.read_bytes():
                changed.append(rel)
        # files deleted or added
        for p in sorted(self.pristine.rglob("*")):
            if not p.is_file() or _skip_top(p, self.pristine):
                continue
            rel = str(p.relative_to(self.pristine))
            if not (self.workspace / rel).exists() and rel not in changed:
                changed.append(rel)
        return changed

    def unified_diff(self) -> str:
        parts = []
        for rel in self.changed_files():
            a = self.pristine / rel
            b = self.workspace / rel
            a_lines = a.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True) if a.exists() else []
            b_lines = b.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True) if b.exists() else []
            parts.extend(difflib.unified_diff(
                a_lines, b_lines, fromfile=f"a/{rel}", tofile=f"b/{rel}", lineterm="\n"))
        return "".join(parts)

    def diff_digest(self) -> str:
        return hashlib.sha256(self.unified_diff().encode("utf-8")).hexdigest()


def _skip_top(p: Path, root: Path) -> bool:
    rel = p.relative_to(root)
    return any(_skip(part) for part in rel.parts[:-1])


def _glob_to_regex(g: str) -> str:
    out = ""
    for ch in g:
        out += {"*": "[^/]*", "?": ".", ".": r"\."}.get(ch, ch)
    return out + "$"


def tool_result_str(result: Any) -> str:
    """Compact string form of a tool result for the model + trace."""
    if isinstance(result, dict):
        return json.dumps(result, ensure_ascii=False)[:4000]
    return str(result)[:4000]
