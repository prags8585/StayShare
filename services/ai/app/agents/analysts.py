"""The three analysis agents: Property Matching, Review and Risk, Fairness and Bias Auditor (PDF 7.1).

Round 0: each consumes ONLY ai.parsed, so none can see another's answer, ranks the pool independently with its own
deterministic scoring, runs one reflection check, and publishes a top 10 to debate.round.0.
Round 2: each reads the chair's challenges from debate.round.1, answers the ones addressed to it with evidence it
looks up itself (properties, reviews, reservations), and casts one vote: KEEP, SWITCH or ABSTAIN, with a reason.

Debug faults (only when DEBUG_FAULTS=true, passed through ai.parsed.debug):
  delay_agent=<me>, delay_ms=N   publish round 0 N ms late (in the background, so other debates are not blocked)
  invalid_agent=<me>             publish a malformed opinion; the chair's harness must reject it
"""

from __future__ import annotations

import asyncio
import logging
import statistics
from typing import Any

from app import dal
from app.agents import base
from app.harness.reflection import reflect
from app.scoring import core
from stayshare_common.config import get_settings
from stayshare_common.envelope import Envelope
from stayshare_common.ids import new_id
from stayshare_common.topics import Topics

log = logging.getLogger("ai.analysts")
VERSION_KEY = {"matcher": "matcher", "risk": "risk", "fairness": "fairness"}
_background: set[asyncio.Task] = set()


async def _configs(versions: dict[str, str]) -> dict[str, tuple[str, dict[str, Any]]]:
    out = {}
    for agent, default in (("matcher", "matcher-v1"), ("risk", "risk-rules-v1"), ("fairness", "fairness-v1")):
        v = versions.get(agent, default)
        out[agent] = (v, await dal.version_config(v))
    return out


def rank(agent: str, pool: list[core.Prop], req: dict[str, Any], cfgs: dict[str, tuple[str, dict]]
         ) -> list[dict[str, Any]]:
    if agent == "matcher":
        return core.rank_matcher(pool, req, cfgs["matcher"][1])
    if agent == "risk":
        return core.rank_risk(pool, req, cfgs["risk"][1], cfgs["matcher"][1])
    return core.rank_fairness(pool, req, cfgs["fairness"][1])


def confidence(agent: str, ranking: list[dict[str, Any]], n_candidates: int) -> float:
    if not ranking:
        return 0.0
    top = ranking[:3]
    base_c = statistics.fmean(i["score"] for i in top)
    if agent == "risk":
        base_c = statistics.fmean(1 - i.get("risk", 0) for i in top)
    coverage = min(1.0, n_candidates / 10)  # few candidates -> less sure the pool was searched well
    return round(max(0.05, min(0.99, 0.7 * base_c + 0.3 * coverage)), 3)


def _corrupt(task_id: str, agent: str, version: str) -> dict[str, Any]:
    """A deliberately invalid opinion (debug.invalid_agent): valid envelope, nonsense content."""
    return {"task_id": task_id, "agent": agent, "agent_version": version, "confidence": 1.7,
            "ranking": [{"property_id": "00000000-0000-4000-8000-000000000000", "score": 4.2, "reasons": [],
                         "evidence": []}],
            "reflection": {"checks": {}, "outcome": "KEPT"}}


async def build_opinion(agent: str, task_id: str, req: dict[str, Any], versions: dict[str, str],
                        reflection_on: bool) -> tuple[dict[str, Any], dict[str, Any]]:
    pool = await dal.load_pool(req.get("check_in"), req.get("check_out"))
    cfgs = await _configs(versions)
    ranking = rank(agent, pool, req, cfgs)
    ranking, refl = reflect(ranking, pool, req, agent, enabled=reflection_on)
    n = len(core.candidates(pool, req))
    payload = {"task_id": task_id, "agent": agent, "agent_version": cfgs[agent][0], "ranking": ranking,
               "confidence": confidence(agent, ranking, n),
               "reflection": {"checks": refl["checks"], "outcome": refl["outcome"]}, "candidates": n}
    return payload, refl


async def handle_parsed(agent: str, env: Envelope) -> str:
    p = env.payload
    task_id, req = p["task_id"], p["requirements"]
    why = await base.stale(task_id)
    if why:
        return f"STALE_SKIPPED:{why}"
    debug = p.get("debug") or {}
    s = get_settings()
    reflection_on = s.ai_reflection.lower() != "off" and not debug.get("reflection_off")
    payload, refl = await build_opinion(agent, task_id, req, p.get("agent_versions") or {}, reflection_on)
    await dal.save_debate_message(trace_id=env.trace_id, task_id=task_id, round_="0", agent=agent, kind="REFLECTION",
                                  payload={"task_id": task_id, **refl}, event_id=new_id())
    if debug.get("invalid_agent") == agent:
        payload = _corrupt(task_id, agent, payload["agent_version"])

    if debug.get("delay_agent") == agent and debug.get("delay_ms"):
        delay = float(debug["delay_ms"]) / 1000

        async def late() -> None:
            await asyncio.sleep(delay)
            await base.publish(agent, Topics.DEBATE_ROUND_0, task_id, env.trace_id, payload)
            log.info("%s published its delayed opinion for %s after %.0f s", agent, task_id, delay)

        t = asyncio.create_task(late())
        _background.add(t)
        t.add_done_callback(_background.discard)
        return f"DELAYED:{delay:.0f}s"
    await base.publish(agent, Topics.DEBATE_ROUND_0, task_id, env.trace_id, payload)
    return f"OPINION:{len(payload['ranking'])}"


# --------------------------------------------------------------------------------------------- round 2


async def _my_opinion(trace_id: str, agent: str) -> dict[str, Any] | None:
    for m in reversed(await dal.debate_messages(trace_id)):
        if m["agent"] == agent and m["kind"] == "OPINION":
            return m["payload"]
    return None


def vote_and_answers(agent: str, opinion: dict[str, Any], challenges: list[dict[str, Any]],
                     top1_by_agent: dict[str, str | None], pool: list[core.Prop], req: dict[str, Any],
                     risk_cfg: dict[str, Any], fairness_cfg: dict[str, Any]) -> tuple[list[dict], dict]:
    """Deterministic round-2 behaviour: answer my challenges with evidence, then KEEP / SWITCH / ABSTAIN."""
    by_id = {p.property_id: p for p in pool}
    medians = core._median_prices(pool)
    ranking = opinion.get("ranking") or []
    if not ranking:
        return [], {"choice": "ABSTAIN", "property_id": None, "reason": "no candidate passed my filters"}
    mine = ranking[0]["property_id"]
    me = by_id.get(mine)

    def profile(pid: str) -> dict[str, Any] | None:
        return core.risk_profile(by_id[pid], risk_cfg, medians) if pid in by_id else None

    others = {a: pid for a, pid in top1_by_agent.items() if a != agent and pid and pid != mine and pid in by_id}
    answers = []
    for c in challenges:
        about = [pid for pid in c.get("about_property_ids", []) if pid in by_id]
        ev = [{"source": "properties", "ref": pid} for pid in about]
        if c["kind"] == "FAIRNESS":
            flags = core.popularity_bias_flags(pool, {a: v for a, v in top1_by_agent.items() if v and a != agent},
                                               req, fairness_cfg)
            gems = [p.property_id for p in core.candidates(pool, req) if core.is_hidden_gem(p, req, fairness_cfg)]
            text = ("; ".join(flags) if flags else "no popularity or price bias found in the other picks") + (
                f". {len(gems)} listing(s) meet every preference with a high rating but few reviews" if gems else "")
            ev += [{"source": "properties", "ref": g} for g in gems[:3]]
        else:
            parts = []
            for pid in about:
                pr = profile(pid)
                misses = core.soft_constraint_misses(by_id[pid], req)
                parts.append(f"{by_id[pid].title}: risk {pr['risk']:.2f} {pr['severity']}"
                             + (f" ({'; '.join(pr['flags'][:2])})" if pr["flags"] else ", no complaints on record")
                             + (f"; misses {', '.join(misses)}" if misses else "; meets the guest's preferences"))
                if pr["flags"]:
                    ev.append({"source": "reviews", "ref": pid})
            text = " | ".join(parts) or "no property named in the challenge"
        answers.append({"challenge_id": c["challenge_id"], "answer": text, "evidence": ev})

    my_risk = profile(mine)
    safer = sorted((pid for pid in others.values() if profile(pid)["severity"] != "HIGH"
                    and not core.soft_constraint_misses(by_id[pid], req)),
                   key=lambda pid: (profile(pid)["risk"], by_id[pid].nightly_price, pid))
    if agent in ("matcher", "fairness") and my_risk and my_risk["severity"] == "HIGH" and safer:
        tgt = safer[0]
        return answers, {"choice": "SWITCH", "property_id": tgt,
                         "reason": f"my pick has {my_risk['severity']} risk ({'; '.join(my_risk['flags'][:2])}); "
                                   f"{by_id[tgt].title} meets the same preferences with risk "
                                   f"{profile(tgt)['risk']:.2f}"}
    if agent == "risk" and me and core.soft_constraint_misses(me, req) and safer:
        tgt = safer[0]
        return answers, {"choice": "SWITCH", "property_id": tgt,
                         "reason": f"my pick misses {'; '.join(core.soft_constraint_misses(me, req))}; "
                                   f"{by_id[tgt].title} fits the guest and is low risk ({profile(tgt)['risk']:.2f})"}
    if me is None:
        return answers, {"choice": "ABSTAIN", "property_id": None, "reason": "my top pick is no longer in the pool"}
    misses = core.soft_constraint_misses(me, req)
    why = {"matcher": f"best fit: score {ranking[0]['score']:.2f}"
                      + (f" despite {'; '.join(misses)}" if misses else ", meets every preference"),
           "risk": f"lowest risk among good fits ({my_risk['risk']:.2f} {my_risk['severity']})",
           "fairness": ("meets every preference and is not chosen for popularity"
                        + (f" (rated {me.rating} from {me.review_count} reviews)" if me.rating else ""))}[agent]
    return answers, {"choice": "KEEP", "property_id": mine, "reason": why}


async def handle_round1(agent: str, env: Envelope) -> str:
    p = env.payload
    task_id = p["task_id"]
    opinion = await _my_opinion(env.trace_id, agent)
    if opinion is None or opinion.get("agent") != agent or opinion.get("confidence", 0) > 1:
        return "NOT_IN_DEBATE"  # I did not publish a valid opinion (late, failed or rejected): nothing to defend
    task = await dal.get_task(task_id)
    req = (task or {}).get("parsed_request") or {}
    pool = await dal.load_pool(req.get("check_in"), req.get("check_out"))
    cfgs = await _configs((task or {}).get("agent_versions") or {})
    mine = [c for c in p.get("challenges", []) if c.get("to_agent") == agent]
    answers, vote = vote_and_answers(agent, opinion, mine, p.get("disagreement", {}).get("top1_by_agent", {}),
                                     pool, req, cfgs["risk"][1], cfgs["fairness"][1])
    await base.publish(agent, Topics.DEBATE_ROUND_2, task_id, env.trace_id,
                       {"task_id": task_id, "agent": agent, "responses": answers, "vote": vote})
    return f"VOTE:{vote['choice']}"


def handler(agent: str):
    async def _h(env: Envelope) -> str:
        if env.event_type == Topics.AI_PARSED:
            return await handle_parsed(agent, env)
        if env.event_type == Topics.DEBATE_ROUND_1:
            return await handle_round1(agent, env)
        return "IGNORED"

    return _h
