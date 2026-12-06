"""Opt-in local Nginx contract checks; these are NOT AWS deployment evidence."""
import os
import subprocess
import time
import uuid
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.environ.get("RUN_AWS_PROXY_TESTS") != "1", reason="opt-in Docker proxy test")


def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture(scope="module")
def origin():
    network = "stayshare-proxy-test-" + uuid.uuid4().hex[:8]
    front, back = network + "-front", network + "-back"
    docker("network", "create", network)
    try:
        docker("run", "-d", "--name", back, "--network", network, "--network-alias", "gateway",
               "-v", f"{ROOT}/deploy/aws/proxy_probe.py:/probe.py:ro",
               "python:3.11-slim", "python", "/probe.py")
        docker("run", "-d", "--name", front, "--network", network, "-p", "127.0.0.1::80",
               "-v", f"{ROOT}/frontend/nginx.production.conf:/etc/nginx/nginx.conf:ro",
               "-v", f"{ROOT}/frontend/dist:/usr/share/nginx/html:ro", "nginx:1.27-alpine")
        port = docker("port", front, "80/tcp").rsplit(":", 1)[1]
        url = "http://127.0.0.1:" + port
        for _ in range(50):
            try:
                if httpx.get(url + "/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        else:
            raise AssertionError("Nginx test frontend did not start")
        yield url
    finally:
        # Only exact disposable resources created by this fixture; no volumes or user containers.
        subprocess.run(["docker", "rm", "-f", front, back], capture_output=True, check=False)
        subprocess.run(["docker", "network", "rm", network], capture_output=True, check=False)


@pytest.mark.parametrize("path", ["/", "/properties/some-id", "/messages", "/assistant/task-id"])
def test_spa_refresh(origin, path):
    r = httpx.get(origin + path, headers={"Accept": "text/html"})
    assert r.status_code == 200 and '<div id="root"' in r.text


@pytest.mark.parametrize("path", ["/properties/get", "/messages/send", "/auth/login"])
def test_json_post_preserves_body(origin, path):
    r = httpx.post(origin + path, json={"check": "body-preserved"})
    assert r.status_code == 200
    assert r.json() == {"method": "POST", "path": path, "body": '{"check":"body-preserved"}'}


@pytest.mark.parametrize("path", ["/ws?token=dummy", "/ai/tasks/task-id/stream?token=dummy"])
def test_websocket_upgrade(origin, path):
    r = httpx.get(origin + path, headers={"Connection": "Upgrade", "Upgrade": "websocket",
        "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==", "Sec-WebSocket-Version": "13"})
    assert r.status_code == 101
    assert r.headers["sec-websocket-accept"] == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="
