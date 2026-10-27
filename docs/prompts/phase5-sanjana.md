# Phase 5 prompt: Sanjana (Person E)

One extra setup step first: `ollama pull llama3.1:8b` (or `llama3.2:3b` on a laptop with 8 GB RAM or less,
and set `OLLAMA_MODEL` in `.env`). Then paste everything in the block into your AI tool, opened in the repo folder.

```text
I am Sanjana, Person E on the StayShare team. You are helping me build Phase 5 (AI agents and debate) in
this repo.

First read, fully: main.md (source of truth, especially Phase 5, Section 6.3 topics and payloads,
Section 7.2 AI collections, Section 8.4 AI endpoints) and docs/Airbnb_Distributed_Systems_Project.pdf
(Section 7 and 13.5-13.11). Then read what Phase 1 already built: shared/stayshare_common/,
services/ai/ (including app/agents/run.py), docker-compose.yml (ai-service + ai-parser, ai-matcher, ai-risk,
ai-fairness, ai-explainer, ai-chair containers), db/seed/data/traps.json (trap properties designed to make
agents disagree), scripts/samples/ai.*.json and debate.*.json, frontend/src/features/ai/.

Rules (from main.md Section 0 and 4.2):
- Only edit files in: services/ai/, frontend/src/features/ai/, eval/, docs/api/ai.md,
  docs/report/evaluation.md, evidence/ai/. You may ADD files in tests/e2e/ and docs/decisions/.
- Never edit protected files (shared/, docker-compose.yml, gateway/, Makefile, db/, frontend/src/app/,
  frontend/src/shared/, .github/). If one must change, stop and tell me exactly what and why.
- Every agent-to-agent message goes through Kafka; no direct HTTP between agents. Use exactly the topics,
  payload fields, keys (trace_id) and consumer group names in main.md 6.3.
- Ranking scores are deterministic Python; the LLM (Ollama, OLLAMA_URL/OLLAMA_MODEL from env, temperature 0,
  seed 42, JSON-schema format) is only for parsing text, explanations and wording, with fallbacks.
- Read properties/reviews/reservations read-only (MySQL + Mongo); write only the ai_* collections and
  debate_messages.
- Use stayshare_common: run_consumer, EventProducer/make_event, MongoIdempotency, trace_step, ApiError.

Build everything in main.md "Phase 5, Person E", following its code layout: the /ai REST endpoints and
WS /ai/tasks/{task_id}/stream; the harness (state machine, plan, output validation, deadlines, safety,
reflection); the 6 agents; the 3-round debate with the written decision rule; human approve/edit/reject;
versioned agent configs with promote/rollback; the eval/ benchmark scripts (requests.json with 50 requests,
label_tool.py, agreement.py, run_benchmark.py for the 4 configurations + baseline).
Mandatory #3: three concurrent debates with trace isolation (tests/e2e/test_three_debates.py).
Mandatory #5: delayed agent -> timeout -> partial result with missing_agents; plus the invalid-output case.
Frontend: /assistant and /assistant/:taskId live debate view (not just a spinner), /host/assistant.

Work in small steps, starting with the harness and one agent end to end before adding the rest. Before
writing code, list: what already exists, what is missing, and the files you will create. After each step:
run `make lint test`, `make up` and a real request through http://localhost:8080/ai/requests; then give me
a commit message. Every item in Phase 5's Definition of Done needs an automated test. Explain your design
decisions briefly so I can defend them live (PDF 13.15).
```
