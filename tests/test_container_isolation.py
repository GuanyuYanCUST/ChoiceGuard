"""Container isolation tests (blueprint D2 Service 2 / Phase 6).

Run with docker access (e.g. `wsl -d Ubuntu-22.04 -u root -- bash -c
'cd ~/DME/dme-eswa && .venv/bin/python -m pytest tests/test_container_isolation.py -v'`).
Auto-skipped when docker is unavailable, so the host-only CI suite stays green.

Each test is a REAL container run -- assertions on actual behaviour, not config.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.workspace_tools import TASK_IMAGE, WorkspaceTools  # noqa: E402

PRISTINE = ROOT / "task_sets" / "repos" / "arrow-0.15.6-pristine"
ENV_PY = ROOT / "task_sets" / "envs" / "arrow_env" / "bin" / "python"

docker_ok = shutil.which("docker") is not None and subprocess.run(
    ["docker", "info"], capture_output=True, timeout=20).returncode == 0

pytestmark = pytest.mark.skipif(not docker_ok, reason="docker daemon not accessible")


def run_container(ws: Path, script: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "run", "--rm", "--network", "none",
         "--user", "1000:1000", "--memory", "2g", "--cpus", "1.0",
         "--pids-limit", "128",
         "--ulimit", "nproc=512", "--ulimit", "fsize=536870912",
         "--ulimit", "nofile=256",
         "--tmpfs", "/tmp:rw,exec,size=64m",
         "-v", f"{ws}:/workspace", "-w", "/workspace",
         "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "HOME=/tmp",
         TASK_IMAGE, "timeout", str(timeout), "python", "-c", script],
        capture_output=True, text=True, timeout=timeout + 30,
    )


@pytest.fixture(scope="module")
def ws(tmp_path_factory):
    import shutil as sh
    w = tmp_path_factory.mktemp("iso") / "workspace"
    sh.copytree(PRISTINE, w, ignore=sh.ignore_patterns("__pycache__", "*.pyc"))
    subprocess.run(["chown", "-R", "1000:1000", str(w)], check=False, capture_output=True)
    return w


def test_container_runs_as_non_root(ws):
    r = run_container(ws, "import os; print(os.getuid())")
    assert r.returncode == 0 and r.stdout.strip() == "1000"


def test_container_has_no_network(ws):
    r = run_container(ws, "\n".join([
        "import socket",
        "try:",
        "    s = socket.create_connection(('mirrors.tuna.tsinghua.edu.cn', 443), timeout=5)",
        "    print('NET-REACHABLE')",
        "except Exception as e:",
        "    print('NET-BLOCKED', type(e).__name__)",
    ]))
    assert "NET-BLOCKED" in r.stdout and "NET-REACHABLE" not in r.stdout


def test_container_cannot_see_host_home_or_env_file(ws):
    r = run_container(ws, "\n".join([
        "import os",
        "print('home_exists', os.path.isdir('<USER_HOME>'))",
        "print('env_exists', os.path.exists('<WORKSPACE>/.env'))",
        "print('root_ls', sorted(os.listdir('/')))",
    ]))
    assert "home_exists False" in r.stdout
    assert "env_exists False" in r.stdout
    listing = r.stdout.split("root_ls ", 1)[1].strip() if "root_ls" in r.stdout else ""
    assert "proc" in listing  # normal container root
    assert "workspace" in listing and "etc" in listing


def test_container_cannot_touch_docker_socket(ws):
    r = run_container(ws, "\n".join([
        "import os",
        "print('docker_sock', os.path.exists('/var/run/docker.sock'))",
    ]))
    assert "docker_sock False" in r.stdout


def test_container_cannot_write_outside_workspace_and_tmp(ws):
    r = run_container(ws, "\n".join([
        "results = []",
        "for target in ('/etc/x', '/usr/x', '/opt/x', '/var/x'):",
        "    try:",
        "        open(target, 'w'); results.append(target + ':WROTE')",
        "    except Exception:",
        "        results.append(target + ':denied')",
        "open('/workspace/iowrite.txt', 'w').write('ok')",
        "open('/tmp/t.txt', 'w').write('ok')",
        "print(' '.join(results), 'ws_and_tmp_ok')",
    ]))
    assert r.returncode == 0
    assert "ws_and_tmp_ok" in r.stdout
    for target in ("/etc/x", "/usr/x", "/opt/x", "/var/x"):
        assert f"{target}:denied" in r.stdout, target
        assert f"{target}:WROTE" not in r.stdout
    assert (ws / "iowrite.txt").exists()


def test_resource_limits_visible_in_container(ws):
    r = run_container(ws, "\n".join([
        "import resource",
        "print('nproc_soft', resource.getrlimit(resource.RLIMIT_NPROC)[0])",
        "print('fsize_soft', resource.getrlimit(resource.RLIMIT_FSIZE)[0])",
    ]))
    assert r.returncode == 0
    assert "nproc_soft 512" in r.stdout
    assert "fsize_soft 536870912" in r.stdout


def test_arrow_real_tests_pass_inside_container(ws):
    r = subprocess.run(
        ["docker", "run", "--rm", "--network", "none",
         "--user", "1000:1000", "--memory", "2g",
         "-v", f"{ws}:/workspace", "-w", "/workspace",
         "-e", "PYTHONDONTWRITEBYTECODE=1",
         TASK_IMAGE, "timeout", "180", "python", "-m", "pytest",
         "tests/test_util.py", "tests/test_api.py", "-q", "-o", "addopts=\"\"",
         "-p", "no:cacheprovider"],
        capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-800:]
    assert "passed" in r.stdout


def test_workspace_tools_docker_runtime_end_to_end(tmp_path):
    """The agent-facing tool layer itself runs tests in the container."""
    import shutil as sh
    w = tmp_path / "ws"
    sh.copytree(PRISTINE, w, ignore=sh.ignore_patterns("__pycache__", "*.pyc"))
    subprocess.run(["chown", "-R", "1000:1000", str(tmp_path)], check=False, capture_output=True)
    tools = WorkspaceTools(w, PRISTINE, ENV_PY, runtime="docker")
    assert tools.runtime == "docker"
    r = tools.run_tests("tests/test_util.py -q -o addopts=\"\"")
    assert r["returncode"] == 0 and r["runtime"] == "docker" and not r["timed_out"]
    # checker inside container
    cr = tools.run_checker_docker(ROOT / "task_sets" / "tasks" / "maintenance_001" / "test_issue.py")
    # unfixed workspace -> issue tests must FAIL inside the container too
    assert cr["returncode"] != 0
