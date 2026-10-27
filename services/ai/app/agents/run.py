"""Entry point for every AI agent container (owner E, main.md Phase 5).

    python -m app.agents.run --agent parser|matcher|risk|fairness|explainer|chair

TODO(owner E): dispatch to app/agents/<agent>.py, each a run_consumer() loop on its topics.
"""

import argparse

from stayshare_common.stub import run_idle

AGENTS = ("parser", "matcher", "risk", "fairness", "explainer", "chair", "coach")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", required=True, choices=AGENTS)
    args = parser.parse_args()
    run_idle(f"ai-{args.agent}", owner="E")


if __name__ == "__main__":
    main()
