# Evidence: AI agents and debate (Phase 5, PDF 13.13)

All produced on the team stack (`make up`, seeded), through the gateway, with the local LLM (`OLLAMA_MODEL=qwen3:4b`).

| What | How to reproduce | Result (2026-11-27) |
|---|---|---|
| Unit tests: scoring, decision rule, harness, parser, explainer guard, coach, benchmark | `cd services/ai && pytest` | 54 passed |
| Approval rules, live stream, notification push, versions promote/rollback | `pytest -m integration tests/e2e/test_ai_approval.py -s` | PASSED |
| **Mandatory #3** three concurrent debates, trace isolation | `pytest -m integration tests/e2e/test_three_debates.py -s` | PASSED: 3 traces, 1 partition each, own city, rebuild equal |
| **Mandatory #5** delayed risk agent → timeout → partial result | `pytest -m integration tests/e2e/test_agent_faults.py -s` | PASSED: +60 s, `missing_agents=["risk"]`, recommendation changed |
| Invalid agent output rejected | same file | PASSED: `REJECTED_OUTPUT` with field-level reasons |
| Full stored debate for one request | `GET /ai/tasks/<id>` + Mongo `debate_messages.find({trace_id})` | 12 messages: 3 opinions, 3 reflections, 1 challenge set, 3 votes, verdict, explanation |
| Verdict rebuilt from stored messages | `GET /ai/tasks/<id>/rebuild` | `equal: true` on every run |
| Live UI | `/assistant` → San Jose example | plan, 3 agent cards, disagreement 55%, 4 challenges, votes, verdict, dissent, explanation, approve → booking form prefilled |
| Benchmark (PDF 7.3.1) | `eval/run_benchmark.py --labels labeler_A` / `labeler_A_full` / `labeler_LLM` | all agents beat baseline by ~+0.2 P@10 |
| Qualitative cases (PDF 7.3.3) | `eval/qualitative.py --labels labeler_A_full` | `eval/results/qualitative.md` |
| Fairness tests (PDF 13.7) | `eval/fairness_tests.py [--risk risk-rules-v2]` | 1 unfair (v1) → inconclusive (v2) |
| Weight change (PDF 13.6) | `eval/weight_change.py --weight location --to 0.5` | top 5 changes, final pick holds |
| Debate timings (PDF 9) | `eval/debate_timings.py` | verdict p50 13 s, result p50 29 s |
| HITL study (PDF 7.3.2) | `eval/hitl_report.py --batch hitl-1` | 15 human + 20 simulated, 100% approved |
| Self-improvement (PDF 7.5.4) | `eval/propose_version.py`; matcher-v2 benchmark | rejected (0 edits) + matcher-v2 candidate with before/after |

Numbers and the explanation of each case: [`docs/report/evaluation.md`](../../docs/report/evaluation.md).
