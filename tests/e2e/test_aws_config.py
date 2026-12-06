"""Offline regression checks for AWS isolation. No cloud credentials or Docker daemon required."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deploy/aws"))
spec = importlib.util.spec_from_file_location("jmeter_aws", ROOT / "deploy/aws/jmeter_aws.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture(scope="module")
def config():
    env = {**os.environ, **{k: "a" * 64 for k in ("MYSQL_PASSWORD", "MYSQL_ROOT_PASSWORD", "MONGO_PASSWORD",
           "MONGO_ROOT_PASSWORD", "REDIS_PASSWORD", "JWT_SECRET", "DEMO_PASSWORD")}}
    r = subprocess.run(["docker", "compose", "--env-file", "/dev/null", "-f", "deploy/aws/compose.yaml",
                        "config", "--format", "json"], cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def test_only_frontend_public(config):
    for name, service in config["services"].items():
        for port in service.get("ports", []):
            assert name == "frontend" or port.get("host_ip") == "127.0.0.1", name


def test_no_dev_flags_or_secrets(config):
    for name, service in config["services"].items():
        env = service.get("environment", {})
        if "JWT_SECRET" in env:
            assert env["DEBUG_FAULTS"] == "false", name
            assert len(env["JWT_SECRET"]) >= 64
            assert "@mysql:3306" in env["MYSQL_URL"]
            assert "authSource=stayshare" in env["MONGO_URL"]


def test_internal_kafka_listener(config):
    kafka = config["services"]["kafka"]
    assert not kafka.get("ports")
    assert kafka["environment"]["KAFKA_ADVERTISED_LISTENERS"] == "PLAINTEXT://kafka:9092"
    assert config["services"]["ai-parser"]["depends_on"]["kafka-init"]["condition"] == "service_completed_successfully"


@pytest.mark.parametrize("url", ["http://localhost", "http://127.0.0.1", "http://10.0.0.1",
                                     "http://host/path", "http://user:pass@host", "ftp://host"])
def test_load_runner_rejects_wrong_targets(url):
    with pytest.raises(ValueError):
        module.target(url)


def test_load_runner_accepts_public_https():
    assert module.target("https://demo.example.org") == ("https", "demo.example.org", 443)


@pytest.mark.parametrize("name", ["search_cache", "booking_request", "ai_configs"])
def test_jmeter_can_target_aws_and_https(name):
    path = ROOT / "perf/jmeter" / f"{name}.jmx"
    ElementTree.parse(path)
    text = path.read_text()
    assert "${__P(protocol,http)}" in text
    assert "${__P(password,password123)}" in text
