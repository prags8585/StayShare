"""Explanation Skill (PDF 7.1, 13.6): debate.verdict -> plain language -> debate.explanation.

Measured evidence (numbers taken from the stored verdict and the property records) is kept apart from the generated
text, and `generated_text_flag` is always true, so a reader can see which part is fact and which part is wording.
The LLM only rephrases the measured facts; if it is slow or down, a template writes the same facts.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from app import dal
from app.agents import base
from app.llm import router, semantic_cache
from app.llm.ollama import generate_json, record_outcome
from stayshare_common.config import get_settings
from stayshare_common.envelope import Envelope
from stayshare_common.topics import Topics

log = logging.getLogger("ai.explainer")

SYSTEM = ("You explain a rental recommendation to a guest. Put any thinking in `reasoning` (at most 2 sentences). "
          "Put the guest-facing text in `explanation`: 3 to 5 short sentences using ONLY the facts given: why the "
          "recommended home was chosen, why the alternative ranked lower, which risks remain, which agents "
          "disagreed. No markdown, no invented details.")
# A reasoning model (qwen3) writes its thinking somewhere; giving it a field keeps it out of the explanation.
SCHEMA = {"type": "object", "properties": {"reasoning": {"type": "string"}, "explanation": {"type": "string"}},
          "required": ["reasoning", "explanation"]}


def measured_evidence(v: dict[str, Any], props: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rec, alt = v["recommended_property_id"], (v.get("rejected_alternative") or {}).get("property_id")
    facts = v.get("facts") or {}
    out = []
    for pid, role in ((rec, "recommended"), (alt, "rejected_alternative")):
        if not pid:
            continue
        p, f = props.get(pid, {}), facts.get(pid, {})
        out.append({"role": role, "property_id": pid, "title": p.get("title"), "nightly_price": p.get("nightly_price"),
                    "rating": p.get("rating"), "review_count": p.get("review_count"),
                    "match_score": f.get("match"), "risk": f.get("risk"), "risk_severity": f.get("severity"),
                    "votes": v.get("vote_tally", {}).get(pid, 0)})
    return out


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, int | float) else None


def deciding_factor(v: dict[str, Any], ev: list[dict[str, Any]]) -> str:
    """The measured reason the winner beat the alternative, computed (not generated) so the LLM only rephrases it."""
    rec = next((e for e in ev if e["role"] == "recommended"), None)
    alt = next((e for e in ev if e["role"] == "rejected_alternative"), None)
    if not rec or not alt:
        return "Every agent picked the same home."
    if v["outcome"] == "CONSENSUS":
        return f"{rec['title']} won a majority of the agents' votes ({rec['votes']} vs {alt['votes']})."
    if alt.get("risk_severity") == "HIGH":
        return f"{alt['title']} was dropped because its risk is HIGH; {rec['title']} is the best remaining fit."
    better, worse = [], []
    for key, label, higher_is_better in (("risk", "risk", False), ("match_score", "match score", True),
                                         ("nightly_price", "nightly price", False)):
        a, b = _num(rec.get(key)), _num(alt.get(key))
        if a is None or b is None or round(a, 2) == round(b, 2):
            continue
        (better if (a > b) == higher_is_better else worse).append(f"{label} {a:.2f} vs {b:.2f}")
    s = f"With no majority, the chair's rule (half fit, half safety) favoured {rec['title']}"
    s += f": better on {', '.join(better)}" if better else ""
    s += f"; worse on {', '.join(worse)}, which was outweighed" if worse else ""
    return s + "."


def contradictions(text: str, ev: list[dict[str, Any]]) -> list[str]:
    """Comparative claims in the generated text that the measured numbers contradict (a hallucination guard)."""
    rec = next((e for e in ev if e["role"] == "recommended"), None)
    alt = next((e for e in ev if e["role"] == "rejected_alternative"), None)
    if not rec or not alt:
        return []
    def key_of(e: dict[str, Any]) -> str:  # "Quiet 2BR Apartment in Rose Garden" -> "rose garden"
        title = str(e.get("title") or "").lower()
        return title.rsplit(" in ", 1)[-1] if " in " in title else title

    names = {"rec": key_of(rec), "alt": key_of(alt)}
    checks = (("rating", ("higher rating", "higher guest rating", "better rating", "better guest rating",
                          "higher-rated", "rated higher", "perfect rating"), True),
              ("match_score", ("better match", "higher match", "stronger match"), True),
              ("nightly_price", ("cheaper", "lower price", "less expensive", "more affordable"), False))
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+", text.lower()):
        for key, phrases, higher_claimed in checks:
            for ph in phrases:
                pos = sentence.find(ph)
                if pos < 0:
                    continue
                # the claim is about whichever home is named closest before the phrase (default: the recommended)
                before = sentence[:pos]
                last = {who: before.rfind(n) for who, n in names.items() if n}
                subject = max(last, key=last.get) if last and max(last.values()) >= 0 else "rec"
                me, other = (rec, alt) if subject == "rec" else (alt, rec)
                a, b = _num(me.get(key)), _num(other.get(key))
                if a is None or b is None:
                    continue
                if (a > b) != higher_claimed or a == b:
                    out.append(f"claims {me['title']} has the {'higher' if higher_claimed else 'lower'} {key} "
                               f"({a} vs {b})")
    return sorted(set(out))


def template(v: dict[str, Any], ev: list[dict[str, Any]]) -> str:
    rec = next((e for e in ev if e["role"] == "recommended"), {})
    alt = next((e for e in ev if e["role"] == "rejected_alternative"), None)
    price = f"${rec['nightly_price']:.0f}/night" if rec.get("nightly_price") else "within budget"
    rating = f", rated {rec['rating']}" if rec.get("rating") else ""
    s = [f"We recommend {rec.get('title', 'this home')} ({price}{rating})."]
    s.append(deciding_factor(v, ev))
    if alt:
        s.append(f"{alt.get('title', 'The alternative')} ranked lower: {v['rejected_alternative']['why_lower']}.")
    risks = [r for r in v.get("risks", []) if not r.startswith("no risk")]
    s.append("Remaining risks: " + "; ".join(risks[:2]) + "." if risks else "No risk signals were found for it.")
    if v.get("dissent"):
        s.append("Disagreed: " + ", ".join(sorted({d["agent"] for d in v["dissent"]})) + ".")
    if v.get("missing_agents"):
        s.append(f"Limitation: {', '.join(v['missing_agents'])} did not answer in time.")
    return " ".join(s)


async def explain(v: dict[str, Any], use_llm: bool = True, perf: dict[str, Any] | None = None,
                  meta: dict[str, Any] | None = None) -> tuple[str, list[dict[str, Any]], str]:
    ids = [x for x in (v["recommended_property_id"], (v.get("rejected_alternative") or {}).get("property_id")) if x]
    props = await dal.property_summaries(ids)
    ev = measured_evidence(v, props)
    fallback = template(v, ev)
    if not use_llm:
        return fallback, ev, "template"
    lines = []
    for e in ev:
        lines.append(f"{e['role'].replace('_', ' ')}: {e['title']}, ${e['nightly_price']}/night, guest rating "
                     f"{e['rating']} from {e['review_count']} reviews, match score {e['match_score']}, risk "
                     f"{e['risk']} ({e['risk_severity']}), votes {e['votes']}")
    facts = ("Facts:\n" + "\n".join(lines) + f"\nDeciding factor (use this, do not change it): "
             f"{deciding_factor(v, ev)}\nHow decided: {v['outcome']}. Why the alternative ranked lower: "
             f"{(v.get('rejected_alternative') or {}).get('why_lower')}. Remaining risks: {v.get('risks')}. "
             f"Agents that disagreed: {[(d['agent'], d['reason']) for d in v.get('dissent', [])]}. "
             f"Agents that did not answer: {v.get('missing_agents') or 'none'}.")
    meta = meta if meta is not None else {}
    out, source = None, "llm"
    if perf and perf.get("semantic_cache"):  # same facts -> same explanation (key = the measured facts text)
        out, meta["cache"] = await semantic_cache.lookup("explain", facts)
        source = "cache" if out is not None else "llm"
    if out is None:
        model = None
        if perf is not None:
            tier, why = router.route_explanation(v) if perf.get("routing") else ("frontier", "no routing")
            model = router.models()[tier]
            meta.update(tier=tier, route_reason=why, model=model)
        timeout = max(5, get_settings().ai_explain_timeout_s - 5)  # same deadline in every mode (fair comparison)
        out = await generate_json(SYSTEM, facts, SCHEMA, timeout_s=timeout, max_tokens=600, model=model,
                                  purpose="explain", tag=(perf or {}).get("tag"))
        if out and perf and perf.get("semantic_cache"):
            await semantic_cache.store("explain", facts, out)
    text = (out or {}).get("explanation", "").strip()
    tag = (perf or {}).get("tag")
    if len(text) <= 40:
        await record_outcome("explain", "fallback", tag)
        return fallback, ev, "template"
    wrong = contradictions(text, ev)
    await record_outcome("explain", "fallback" if wrong else source, tag)
    if wrong:  # never show the guest a sentence the measured numbers contradict
        log.warning("llm explanation contradicted the facts (%s); using the template", "; ".join(wrong))
        return fallback, ev, "template (llm contradicted facts: " + "; ".join(wrong) + ")"
    return text, ev, "llm"


async def handle(env: Envelope) -> str:
    v = env.payload
    task = await dal.get_task(v["task_id"])
    if task and task["status"] != "EXPLAINING":  # the chair already finished it (template after the deadline)
        return f"STALE_SKIPPED:task is {task['status']}"
    debug = ((task or {}).get("debug") or {})
    text, ev, method = await explain(v, use_llm=not debug.get("no_llm"), perf=(task or {}).get("perf"))
    await base.publish("explainer", Topics.DEBATE_EXPLANATION, v["task_id"], env.trace_id, {
        "task_id": v["task_id"], "explanation_text": text, "measured_evidence": ev, "generated_text_flag": True,
        "method": method})
    return f"EXPLAINED:{method}"
