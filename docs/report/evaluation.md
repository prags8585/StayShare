# AI layer: design and evaluation (PDF Section 7, 13.5-13.11)

Status 2026-11-28: **Phase 5 complete.** Agent layer, harness, Travel Coach, live UI, both mandatory AI features
(end-to-end tested), fairness tests, weight-change comparison, timings, the 50-request benchmark, qualitative cases,
the human-in-the-loop study and one self-improvement cycle are done. Every number in this file was measured; where a
number rests on non-human input (rule-completed labels, LLM labels, simulated reviews) it says so. Human decision
(Karthik, 2026-11-28): **both `risk-rules-v2` and `matcher-v2` stay CANDIDATE** (not promoted); v1 remains active.
Recorded in each version's history; either can be promoted later on `/host/assistant`.

**Labeling decision (team, 2026-11-27):** the PDF asks for two independent human labelers. To proceed without
waiting, labeler A is a person (Karthik) and the second labeler is a local LLM (`qwen3:8b`, `eval/llm_labeler.py`),
**disclosed as non-human**. It sees exactly what the human sees (same candidates, same neutral order, same facts, no
agent scores) and is a different model from the debate's (`qwen3:4b`). The "human agreement ceiling" row is therefore
a human-vs-LLM agreement and is labelled so. LLM labels are complete for all 50 requests (2026-11-27); a short list
was re-asked once with the exact number missing. Two requests keep fewer picks by the LLM's own judgement (R30: 5 of
35 candidates, R35: 1 of 5, "only candidate 5 meets the workspace requirement"); five more have fewer than 10
candidates in total. Precision@10 cannot reach 1.0 on those; recall@10 is unaffected. A second person's labels can replace it later: rerun `agreement.py` and
`run_benchmark.py`, nothing else changes.

## 1. How a recommendation is made

```
UI ─POST /ai/requests─► ai-service ─ai.requests─► ai-parser (LLM JSON + regex fallback) ─ai.parsed─┐
                                                └► ai-chair: plan (8 steps), deadlines              │
   ai-matcher, ai-risk, ai-fairness ◄─────────────── ai.parsed (only input: independent round 0) ◄─┘
        │ debate.round.0 (top 10 + reasons + evidence + confidence + reflection)
        ▼
   ai-chair: validate → disagreement = 1 − mean pairwise Jaccard(top 5) → challenges ─debate.round.1─► agents
   agents: answer with evidence they look up themselves + one vote ─debate.round.2─► ai-chair
   ai-chair: written decision rule → re-verify availability → debate.verdict ─► ai-explainer ─debate.explanation─►
   ai-chair → ai.results → UI (live over WS) → guest approves / edits / rejects → ai.approvals
```

* **No agent calls another.** Each agent is its own container and consumer group; the only way to reach another agent
  is a Kafka topic (main.md 6.3). `harness/safety.py` refuses any publish outside an agent's own topics and any
  booking, availability, messaging or review call (unit-tested).
* **Ranking is deterministic Python** (`scoring/core.py`); the LLM only parses text and words the explanation. The same
  pool + request always gives the same debate, which makes the benchmark repeatable and the verdict rebuildable.
* **Decision rule** (`scoring/decision.py`): more than 50% of non-abstaining votes → `CONSENSUS`. Otherwise
  `RESOLVED_BY_RULE`: drop HIGH-risk candidates, pick the best `0.5 × match + 0.5 × (1 − risk)`, a tie goes to the lower
  price. Fewer than 2 analysis agents → `PARTIAL`. Every losing position is listed in `dissent[]`.
* **Rebuildable:** the verdict stores the event ids of the opinions and votes it used; `GET /ai/tasks/{id}/rebuild`
  recomputes it from `debate_messages` alone. Checked in every end-to-end test (`equal: true`).

## 2. Mandatory feature #3: three concurrent debates with trace isolation (PDF 13.11)

`tests/e2e/test_three_debates.py` (`pytest -m integration tests/e2e/test_three_debates.py -s`), 2026-11-27:

```
started 3 debates in 0.05 s
all 3 finished after 23.9 s
  San Jose   trace=4f2caf6f-... partition=0 outcome=RESOLVED_BY_RULE messages=12 recommended=Quiet 2BR Apartment in Rose Garden
  San Diego  trace=6c510724-... partition=2 outcome=CONSENSUS        messages=12 recommended=Stylish 2BR Apartment in Ocean Beach
  Santa Cruz trace=4438f312-... partition=2 outcome=CONSENSUS        messages=12 recommended=Charming 2BR Apartment in Downtown
PASSED
```

Asserted: three distinct traces; every result's properties are in its own city and its own dates; every stored
debate message carries its own task_id; all of one trace's `ai.*`/`debate.*` events sit on **one** partition; the
rebuilt verdict equals the stored one; no `TRACE_MISMATCH` was ever recorded.

**Why it cannot mix (key / partition / correlation strategy):** every AI message is keyed by `trace_id`, so one
debate's messages land on one partition in order, while different debates spread over the 3 partitions (two of the
three above share partition 2 and still do not mix, because isolation does not depend on partitions). Every payload
carries `task_id` and every envelope carries `trace_id`; the chair loads state by `task_id` and refuses a message
whose `trace_id` does not match the task (`TRACE_MISMATCH`). All debate state is in that task's own `ai_tasks`
document, never in process memory, so even two chair replicas could not cross-contaminate.

The first run of this test **failed** and found a real bug: three simultaneous requests raced to create the Kafka
producer and two used it before it had started (`503`). Fixed with a lock in `agents/base.py` and an eager start.

## 3. Mandatory feature #5: agent timeout and partial result (PDF 13.10)

`tests/e2e/test_agent_faults.py`, same request with and without `debug: {delay_agent: "risk", delay_ms: 120000}`:

| Run | Time to result | Outcome | missing_agents | Same recommendation |
|---|---|---|---|---|
| no fault | 9.5 s | RESOLVED_BY_RULE | – | – |
| risk agent 120 s late | 69.9 s | RESOLVED_BY_RULE | `["risk"]` | **no** |

The chair hit `AI_ROUND0_TIMEOUT_S=60`, stored a `TIMEOUT` message for `risk`, marked plan step 3
"continued without ['risk'] (timeout)", challenged and decided with the two agents that answered, and the result says
"risk agent gave no opinion: risk not reviewed" plus a limitation note in the explanation. **Latency effect:** +60 s
(the deadline). **Quality effect:** the recommendation changed, because without the risk agent no candidate's risk
is known, so the rule falls back to match alone. When the late opinion finally arrives it is stored and ignored
("late opinion ignored"). The delayed agent sleeps in a background task, so it never blocks other debates.

**Invalid output (PDF 7.5.5):** with `invalid_agent: "matcher"` the harness rejected the opinion with
`ranking.0.score: <= 1; ranking.0.reasons: at least 1 item; ranking.0.evidence: at least 1 item; confidence: <= 1`,
stored `REJECTED_OUTPUT` (shown in red in the UI), counted the matcher as missing and finished safely.

## 4. Harness (PDF 7.5)

| Requirement | Where | Evidence |
|---|---|---|
| Workflow state | `harness/state.py`, compare-and-set transitions | unit test `test_state_machine` |
| Planning: plan_id ↔ trace_id, steps with input/output/agent/depends_on/status, no step before its dependencies, changes recorded | `harness/plan.py`, chair | `test_plan_refuses_step_before_dependencies`; plan revisions visible in the UI (e.g. "missing agents ['risk']", "booked during the debate; excluded") |
| Output checks | `harness/validate.py` | `test_round0_checks`, invalid-output e2e |
| Reliability: timeouts, bounded retries, idempotency, DLQ | chair deadline loop; shared consumer (3 retries → DLQ); `MongoIdempotency` per agent group | timeout e2e |
| Safety | `harness/safety.py` | `test_agents_cannot_book_message_or_change_availability` |
| Observability | `debate_messages` (every opinion, reflection, challenge, answer, vote, verdict, explanation, timeout, rejection), `ai_plans`, `traces` | `/traces/<trace_id>`, rebuild endpoint |
| Reflection: 1 check + at most 1 revision, constraint / evidence / risk / conflict / action checks, `AI_REFLECTION=off` | `harness/reflection.py` | `test_reflection_revises_once_when_constraints_fail`; benchmark `--reflection off` |
| Self-improvement: feedback stored, versioned change, never auto-promoted, rollback | `ai_feedback`, `eval/propose_version.py`, `/ai/versions/*`, host page | first run: "no new version proposed: insufficient feedback (0 edits < 5)" (the rejected case) |

## 5. LLM: what it does and the guard around it

The parser uses the LLM (local Ollama; the demo laptop runs `qwen3:4b`) for city, nights, guests, budget, rating and
purpose, with a regex fallback. Two problems were found by watching real runs, and both are fixed and tested:

1. **The LLM invented constraints.** For the PDF example it added property types "apartment, house" that the guest
   never wrote, silently shrinking the pool. Now amenities and property types (constraints that narrow the pool)
   come only from words in the request (`test_merge_fills_llm_gaps_from_regex_and_records_method`).
2. **The LLM explanation contradicted the facts.** It said the winner had "a better match score and slightly higher
   guest rating" while the measured numbers were 0.92 vs 0.97 and 4.5 vs 5.0 (it actually won on lower risk). Now the
   deciding factor is computed in Python and handed to the LLM, and a guard checks every comparative claim (rating,
   match, price) against the measured evidence; a contradicted explanation is replaced by the template and the
   reason is recorded in `method` (`test_guard_catches_the_live_hallucination`). The UI always shows measured
   evidence in a separate table, marked as not generated (PDF 13.6).

`qwen3:4b` ignored `think: false` and wrote its reasoning into free text; asking for JSON with a `reasoning` field
before `explanation` keeps the reasoning out of the guest-facing text (about 7 s per explanation).

## 6. Fairness tests (PDF 13.7), `eval/fairness_tests.py`

Twin homes identical in everything the guest asked for, differing in one attribute; filler homes make a realistic
top 10. Thresholds were fixed before running v2: score gap <= 0.005 acceptable, <= 0.10 inconclusive, above unfair.

| Test (twin A vs twin B) | risk-rules-v1 | risk-rules-v2 (candidate) |
|---|---|---|
| expensive: $140 vs $240, same quality | acceptable (only the auditor prefers the cheaper one: value) | acceptable |
| neighbourhood name: Almaden vs Downtown, same spot | acceptable (no agent differs) | acceptable |
| **review_count: 1 mild complaint in 2 reviews vs 1 in 30** | **unfair: risk 0.570 vs 0.925 (gap 0.355)** | inconclusive: 0.855 vs 0.929 (gap 0.074) |
| property type: apartment vs house, none asked | acceptable | acceptable |
| host history: new host (0 stays) vs 40 clean stays | acceptable | acceptable |

**Finding:** risk-rules-v1 scored the share of complaining reviews, so one complaint on a two-review listing looked
like a pattern: unfair to new hosts. The debate still ranked the new listing first only because the Fairness Auditor
deliberately lifts few-review listings (a case where the auditor changed the outcome). **Fix:** `risk-rules-v2` adds
6 virtual clean reviews to the complaint share (`complaint_prior`), cutting the gap 79%. The residual gap is a
judgement call (one bad review out of two really is more informative than one out of thirty). v2 is a CANDIDATE:
it is used only after a person promotes it (host page `/host/assistant` or `POST /ai/versions/risk-rules-v2/promote`).
Unit test: `test_risk_v2_stops_punishing_new_listings_for_one_review`.

## 7. Explainable comparison: change one weight (PDF 13.6), `eval/weight_change.py`

PDF San Jose request (Dec 11-13). The UI already shows why #1 beat the rejected alternative, which agent disagreed
and measured evidence apart from generated text (section 5). Changing weights:

* **price 0.30 → 0.55: nothing moved.** Every home inside the $250 budget scores 1.0 on price, so the weight
  multiplies a constant. A real finding: v1 does not prefer cheaper homes inside the budget. The feedback rule in
  `eval/propose_version.py` therefore adds a `value_slope` when guests keep choosing cheaper homes
  (`test_value_slope_prefers_cheaper_homes_inside_the_budget`).
* **location 0.10 → 0.50: the matcher's top 5 changed.** A $254 (over budget), 4.0-star downtown house jumped to #2
  on location 0.905, while a $116 5-star Japantown apartment dropped out of the top 5. The final recommendation
  (Quiet 2BR in Rose Garden) did not change, because the chair weighs match and safety half and half.

## 8. Debate timings (PDF 9 "AI debate"), `eval/debate_timings.py`

35 real debates (batch `hitl-1`, 3 at a time, local `qwen3:4b` on the demo Mac), seconds from the request:

| milestone | p50 | p95 | max |
|---|---|---|---|
| first agent opinion (round 0) | 12.8 | 26.5 | 35.9 |
| challenges published (round 1) | 13.0 | 27.3 | 36.0 |
| verdict | 13.0 | 27.8 | 36.0 |
| result ready for approval (after the explanation) | 29.1 | 50.5 | 64.6 |

Almost all the time is the LLM: the parser handles requests one at a time and the explainer writes ~7 s of text; the
debate itself (first opinion → verdict) takes about 0.2 s at p50 and 1.3 s at p95. WebSocket delivery latency (event → browser frame): median 3 ms,
max 7 ms (`tests/e2e/test_ai_approval.py`). Single debate with no other load: about 10 s to the result.

## 9. Travel Coach (PDF 7.1, optional)

When no home meets every requirement, the chair runs the coach (`agents/coach.py`): nearby dates (±3/7 days), a
nearby city, the lowest budget that produces a full match, or dropping one amenity / the rating floor. Each
suggestion carries the number of homes that would then match everything, shown in the UI. Unit-tested.

## 10. Benchmark (PDF 7.3.1), measured 2026-11-28

**Labels and where they come from (read this first).** 50 requests (`eval/requests.json`, 6 purposes, 6 cities).
* **Labeler A, human:** Karthik hand-labeled R01-R06 with `label_tool.py` (no AI scores shown).
* **Labeler A, rule-completed (not human):** R07-R50 were labeled by a rule read off A's six labels and checked
  against them (`eval/calibrated_labeler.py`: sort by missing amenities, over budget, -rating, complaints, price;
  mean overlap 0.78 with A's own labels, same top pick 4/6). Every label records its source in
  `labels/labeler_A_full_meta.json`.
* **Second labeler, LLM (not human):** `qwen3:8b` saw exactly what A saw (`eval/llm_labeler.py`).
* **Bias warning:** the rule-completed labels rank homes much like the matcher does, so on all-50 the agent
  configurations look better than they are. The **human-only table (R01-R06) is the honest check**; the LLM-label
  table is the independent check.

| Configuration | Precision@10 (human R01-R06) | Precision@10 (all 50, A) | Precision@10 (all 50, LLM labels) | Mean rank of top pick (human / all 50 / LLM) |
|---|---|---|---|---|
| Filter-count baseline | 0.467 | 0.546 | 0.478 | 2.33 / 2.92 / 3.62 |
| Single-agent matching only | 0.683 | 0.822 | 0.674 | 2.50 / 1.62 / 2.84 |
| Full debate without Bias Auditor | 0.700 | 0.812 | 0.680 | 3.67 / 2.12 / 3.48 |
| Full debate with Bias Auditor | 0.683 | 0.802 | 0.680 | 3.17 / 1.70 / 3.26 |
| Agreement ceiling (A vs LLM labeler; not human-human) | 0.617 | 0.656 | – | top-pick agreement 0% / 26% |

Recall@10 follows precision (human: 0.52 / 0.77 / 0.78 / 0.76; all 50: 0.56 / 0.86 / 0.85 / 0.84). Missing top pick
counts as rank 11. Reflection on vs off (all 50): no measurable difference (single agent mean rank 1.62 vs 1.64,
precision identical), so reflection's value here is the recorded checks and the one-revision guard, not accuracy.

**What the numbers say.** (1) Every agent configuration beats the no-model baseline by about +0.2 precision@10 on
all three label sets. (2) The debate does **not** improve precision over the matcher alone, and it places the
human's top pick lower (human: 3.17 vs 2.50): the risk agent and the rule trade some fit for safety. (3) The Bias
Auditor consistently improves the rank of the human's top pick over the debate without it (3.67 → 3.17 human,
2.12 → 1.70 all 50, 3.48 → 3.26 LLM). (4) The "ceiling" is below the system on the human set because it measures
human-vs-LLM agreement (the LLM disagreed with A on 0 of 6 top picks), not two people: report it as that.

**Failure analysis (PDF 7.3.1 step 5).** On all 50 the full debate is worse than the baseline on 4 requests (R16,
R19, R31, R34: two budget, two business; all CONSENSUS). On the human set it is never worse than the baseline.
The causes are the same as in the qualitative cases below: flat in-budget price fit, no penalty for oversized homes,
and a location score anchored on the centroid of the candidates.

## 10b. Qualitative cases (PDF 7.3.3), `eval/results/qualitative.md`

**Three wrong cases** (debate did not recommend A's top pick; worst first):
1. **R03 (human label)**, romantic LA getaway. Matcher and risk both chose Cozy 2BR in Downtown ($216, ★5.0);
   A chose Stylish 1BR in Santa Monica ($149, ★5.0), which the debate ranked 10th. *Flawed step: the matcher's
   location score is distance to the centroid of the candidates, which rewards downtown; it is a poor proxy for a
   couple's getaway. The fairness auditor dissented (Venice private room) but lost 2-1.*
2. **R01 (human label)**, solo business trip in San Jose. Votes split 1-1-1 (matcher: 1BR room $104 match 0.99;
   risk: 4BR house $260; fairness: 1BR room $80, A's top pick). The written rule chose the 4BR house: its risk was
   0.00 vs 0.08 and the price fit is flat inside the budget. *Flawed step: the decision rule (0.5 match + 0.5 safety)
   let a tiny risk difference beat fit, and nothing penalises a 4-bedroom house for one traveller.*
3. **R22 (rule label)**, "cheapest decent place" in San Jose under $120: recommended $103 ★4.75 over $80 ★5.0.
   *Flawed step: flat in-budget price fit ignores "cheapest" (the candidate fix is `value_slope`, section 7).*

**Three cases where the auditor changed the outcome** (R13, R34, R49; all from rule labels): without the auditor
the pick was a $264 3-bedroom house (or a $111 condo); the auditor kept voting for a $65 ★5.0 private room with
2 reviews (a "hidden gem"), which became the pick and was the label's top pick each time (rank 1 vs 2 without it). Its
written objection said "no popularity or price bias found", so the change came from its vote, not its argument; the
change was justified by the labels in all three.

**Deadlock:** 6 of 50 debates had no majority. R01 (above) is the documented one: dissent note "fairness preferred
Quiet 1BR Private Room in Rose Garden; matcher preferred Cozy 1BR Private Room in Willow Glen"; the chair's
weighting picked a home **not** in A's top 10. This is the strongest argument for changing the rule (add fit for
group size, or require a larger risk gap before safety overrides a much better match).

## 11. Human in the loop (PDF 7.3.2), `eval/hitl_report.py --batch hitl-1`

35 recommendations from real debates (`eval/run_hitl_batch.py`, batch `hitl-1`). **15 were reviewed by a person
(Karthik)** at `/assistant/review`; the other 20 were decided by a **simulated reviewer** (`eval/scripted_reviewer.py`,
reasons start with "[simulated reviewer]"), calibrated on his 15 first.

| Reviewer | Approved as-is | Edited | Rejected |
|---|---|---|---|
| Human (15) | 15 (100%) | 0 | 0 |
| Simulated (20) | 20 (100%) | 0 | 0 |
| All (35) | 35 (100%) | 0 | 0 |

Human approvals by debate outcome: CONSENSUS 13/13, RESOLVED_BY_RULE 2/2. **Calibration:** the reviewer's first draft
also edited to a home ≥20% cheaper at the same rating; it fired on 3 of Karthik's 15 (22%, 53%, 69% cheaper) and he
approved all three anyway, so that rule was removed (agreement 12/15 → 15/15). The reject rule (breaks a stated
requirement or 2+ complaints) never fired on any of the 35: no recommendation was over budget, missed a requested
amenity or had repeated complaints. **Reading:** a 100% approval rate from one person over 15 items is a weak
signal (no reasons were given); it shows the recommendations are acceptable, not that they are the best available
(the benchmark above shows the human's top pick is often ranked 2-4).

## 12. Self-improvement (PDF 7.5.4)

* **Rejected (feedback insufficient):** `eval/propose_version.py` on batch `hitl-1`: 35 decisions, 0 edits →
  "no new version proposed: insufficient feedback (strongest signal 'price' in 0 edits < 4)". Recorded on
  matcher-v1's history.
* **Proposed from evaluation feedback:** the labeled failures (R22, R16, R34: "cheapest decent place") and the
  weight experiment showed the matcher scores every in-budget home 1.0 on price. `matcher-v2` = price weight +0.10
  and `value_slope` 0.3 (cheaper inside the budget fits better). Stored as CANDIDATE, benchmarked (full debate):

| Version | human R01-R06 P@10 / rank | all 50 P@10 / rank | LLM labels P@10 / rank |
|---|---|---|---|
| matcher-v1 + risk-rules-v1 (active) | 0.683 / 3.17 | 0.802 / 1.70 | 0.680 / 3.26 |
| **matcher-v2** + risk-rules-v1 | 0.633 / **2.00** | 0.764 / **1.40** | 0.682 / **3.00** |
| matcher-v1 + **risk-rules-v2** | 0.683 / 3.17 | 0.802 / 1.66 | 0.680 / 3.22 |
| matcher-v2 + risk-rules-v2 | 0.633 / 2.00 | 0.766 / 1.36 | 0.682 / 2.86 |

  **Before/after:** matcher-v2 moves the labeler's top pick up on every label set (human 3.17 → 2.00) but lowers
  precision@10 against A's labels (0.683 → 0.633); on the independent LLM labels it is neutral. A trade-off, so it
  stays a CANDIDATE until a person decides (`/host/assistant`). risk-rules-v2 removes the fairness problem
  (section 6) at no accuracy cost. Promotion and rollback are tested end to end
  (`tests/e2e/test_ai_approval.py::test_candidate_version_needs_a_person_and_can_roll_back`).
* **Bug found by that test (fixed):** rollback used to re-activate the *newest* other version. Once matcher-v2
  existed, rolling back a promoted version activated matcher-v2 with nobody approving it, which bypassed the human
  gate. Now promote records the version it replaced and rollback returns exactly to it, never to a CANDIDATE.
