# AI assistant prompts, one per phase

Use an AI tool that can read and run this repo (Claude Code, Codex, Cursor). A chat-only tool cannot run
Docker or tests and will guess.

## Setup (once)

```bash
git clone https://github.com/prags8585/airbnb-project.git
cd airbnb-project
make up && make seed && make smoke
make venv
```

Then open your AI tool **in the repo folder** and paste your prompt. The course PDF is already in
`docs/Airbnb_Distributed_Systems_Project.pdf`.

| Phase | Person | Prompt |
|---|---|---|
| 2 Users, properties, search, cache | B, Vedant | [phase2-vedant.md](phase2-vedant.md) |
| 3 Bookings and reliability | C, Sreeram | [phase3-sreeram.md](phase3-sreeram.md) |
| 4 Messaging, reviews, real time | D, Poushali | [phase4-poushali.md](phase4-poushali.md) |
| 5 AI agents and debate | E, Sanjana | [phase5-sanjana.md](phase5-sanjana.md) |

## Tips

- Start a new AI session for each chunk of work; long chats drift away from `main.md`.
- If the AI wants to change a protected file (main.md 4.2), stop it and ask Karthik for a small contract PR.
- Before every PR: `git fetch origin && git rebase origin/main && make lint test`. Small PRs every 2 to 3 days.
