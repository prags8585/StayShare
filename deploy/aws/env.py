"""Create private deployment settings without printing credentials. Never overwrites an existing file."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "deploy/aws/runtime"
ENV = RUNTIME / ".env"


def read_env(path: Path = ENV) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text().splitlines()
                if line.strip() and not line.lstrip().startswith("#"))


def main() -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True, mode=0o700)
    if ENV.exists():
        print("Production environment already exists; retained unchanged.")
        return
    values = {k: secrets.token_hex(32) for k in (
        "MYSQL_ROOT_PASSWORD", "MYSQL_PASSWORD", "MONGO_ROOT_PASSWORD", "MONGO_PASSWORD",
        "REDIS_PASSWORD", "JWT_SECRET", "DEMO_PASSWORD")}
    values.update(HTTP_BIND="0.0.0.0", HTTP_PORT="80", OLLAMA_URL="http://ollama:11434",
                  OLLAMA_MODEL="llama3.2:3b", AI_SMALL_MODEL="llama3.2:3b",
                  AI_FRONTIER_MODEL="llama3.1:8b", LLM_TIMEOUT_S="8")
    fd = os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write("\n".join(f"{k}={v}" for k, v in values.items()) + "\n")
    print("Created deploy/aws/runtime/.env (mode 600). Secrets omitted from output.")


if __name__ == "__main__":
    main()
