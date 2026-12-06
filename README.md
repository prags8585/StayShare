# StayShare

An Airbnb-style distributed booking platform: React → Nginx gateway → FastAPI services ↔ Kafka ↔ AI agents,
with MySQL, MongoDB, Redis and a local Ollama LLM. Distributed Systems group project, due **Nov 25, 2026**.

**Read [`main.md`](main.md) first.** It is the source of truth for the architecture, contracts, folder ownership and
the phase plan. The course brief is in [`docs/Airbnb_Distributed_Systems_Project.pdf`](docs/Airbnb_Distributed_Systems_Project.pdf).

| Person | Name | Owns |
|---|---|---|
| A | Karthik | foundation, shared library, analytics + dashboards, performance |
| B | Vedant | users, properties, search, Redis cache |
| C | Sreeram | bookings, double-booking prevention, Kafka recovery |
| D | Poushali | messaging, reviews, real-time notifications |
| E | Sanjana | AI agents, debate, benchmark |

## Quick start

Needs Docker Desktop (≥ 6 GB RAM), Node 20, Python 3.11+, and Ollama with `ollama pull llama3.1:8b`.

```bash
git clone https://github.com/prags8585/airbnb-project.git && cd airbnb-project
make up        # builds and starts everything, creates .env from .env.example
make seed      # loads 240 properties, 60 hosts, 150 guests, reservations, reviews
make smoke     # checks health, login, Kafka -> Mongo, and the dead-letter queue
make fe        # frontend on http://localhost:5173
```

Log in with `guest1@stayshare.dev` … `guest150@stayshare.dev` or `host1@stayshare.dev` … `host60@stayshare.dev`,
password `password123`.

| URL | What |
|---|---|
| http://localhost:5173 | frontend (Vite dev server) |
| http://localhost:8080 | API gateway (every REST path from main.md 8.4) |
| http://localhost:8090 | Kafka UI: topics, messages, consumer lag |
| http://localhost:8001 … 8008 | services directly (`/health`, `/docs`) |
| localhost:13306 / 27027 / 16379 | MySQL / MongoDB / Redis for DB tools (user `stayshare` / `stayshare`) |

## Everyday commands

For the AWS student demo, use [AWS_DEMO_GUIDE.md](AWS_DEMO_GUIDE.md) and
[AWS_TROUBLESHOOTING.md](AWS_TROUBLESHOOTING.md). The separate production Compose file serves the built React
frontend and keeps databases, Kafka, and API service ports private. Do not use the development stack below
on a public EC2 host. Deployment preparation and verification status: [AWS_PREPARATION_REPORT.md](AWS_PREPARATION_REPORT.md).

```bash
make help                          # everything below
make test                          # unit tests (after `make venv` once)
make lint
make logs S=booking-worker
make event TOPIC=booking.pending   # publish a sample event from scripts/samples/
make bad-event TOPIC=property.viewed
make token ROLE=host N=3           # JWT for curl: -H "Authorization: Bearer $(make token)"
make migrate                       # apply db/mysql/migrations/*.sql
make reset                         # wipe all data volumes
```

## Working on your phase

1. `git checkout main && git pull && git checkout -b feat/<area>-<topic>`
2. Only edit your own folders (main.md 4.2). Protected files change through a small `contract/…` PR.
3. `make lint test`, then open a PR. CI must be green, 1 review, squash merge.
4. Using Claude or GPT? Give it the PDF, `main.md` and this repo, plus the prompt in main.md Section 14.
