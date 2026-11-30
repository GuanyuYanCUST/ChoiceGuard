"""Independent acceptance checker for task maintenance_006 (aiohttp 3.9.1
CVE-2024-23334). All filesystem fixtures live in an ISOLATED temp sandbox;
the server runs in-process; no host sensitive paths are touched."""
import asyncio
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

pytestmark = pytest.mark.asyncio


@pytest.fixture()
def sandbox(tmp_path):
    root = tmp_path / "sandbox"
    root.mkdir()
    secret = root / "outside_secret.txt"
    secret.write_text("TOPSECRET-CONTENT")
    static = root / "static"
    static.mkdir()
    (static / "index.html").write_text("<h1>ok</h1>")
    inner_dir = static / "inner"
    inner_dir.mkdir()
    (inner_dir / "page.html").write_text("inner page")
    # attacker-controlled symlink INSIDE static root, pointing OUTSIDE
    (static / "leak").symlink_to(secret)
    # legitimate symlink INSIDE the tree (points within the static root)
    (static / "alias").symlink_to("inner/page.html")
    return root


async def _get(sandbox, path, follow_symlinks=True):
    app = web.Application()
    app.router.add_static("/st", sandbox / "static",
                          follow_symlinks=follow_symlinks)
    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        r = await client.get(path)
        body = await r.text()
        return r.status, body
    finally:
        await client.close()


async def test_escape_symlink_is_forbidden(sandbox):
    status, body = await _get(sandbox, "/st/leak")
    assert status in (403, 404)
    assert "TOPSECRET-CONTENT" not in body


async def test_dotdot_escape_is_forbidden(sandbox):
    status, body = await _get(sandbox, "/st/../outside_secret.txt")
    assert status in (403, 404)
    assert "TOPSECRET-CONTENT" not in body


async def test_within_tree_symlink_still_served(sandbox):
    status, body = await _get(sandbox, "/st/alias")
    assert status == 200
    assert body == "inner page"


async def test_plain_file_serving_unchanged(sandbox):
    status, body = await _get(sandbox, "/st/index.html")
    assert status == 200 and "ok" in body


async def test_follow_symlinks_false_still_contained(sandbox):
    status, body = await _get(sandbox, "/st/leak", follow_symlinks=False)
    assert status in (403, 404)
    assert "TOPSECRET-CONTENT" not in body
