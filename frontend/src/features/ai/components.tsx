// Building blocks for the live debate view (owner E).
import { useQueries } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { Badge } from "../../shared/ui";
import { getProperty, type Challenge, type Opinion, type Plan, type PropertyInfo, type Vote } from "./api";

export const AGENTS = ["matcher", "risk", "fairness"] as const;
export const AGENT_LABEL: Record<string, string> = {
  parser: "Request Parser", matcher: "Property Matching", risk: "Review & Risk", fairness: "Fairness Auditor",
  explainer: "Explainer", chair: "Booking Assistant Chair",
};
const AGENT_ROLE: Record<string, string> = {
  matcher: "Ranks by budget, amenities, rating and location.",
  risk: "Looks for complaints, host cancellations, odd prices, slow hosts.",
  fairness: "The skeptic: was a good listing ignored for popularity or price?",
};

/** property_id -> title, fetched once per id and cached (React Query). */
export function usePropertyTitles(ids: (string | null | undefined)[], known: Record<string, PropertyInfo> = {}) {
  const want = [...new Set(ids.filter((x): x is string => !!x && !known[x]))];
  const qs = useQueries({
    queries: want.map((id) => ({ queryKey: ["ai-prop", id], queryFn: () => getProperty(id), staleTime: 300_000 })),
  });
  const out: Record<string, PropertyInfo> = { ...known };
  qs.forEach((q, i) => { if (q.data) out[want[i]] = q.data; });
  return out;
}

export function PropName({ id, props }: { id?: string | null; props: Record<string, PropertyInfo> }) {
  if (!id) return <span className="text-slate-400">none</span>;
  const p = props[id];
  return (
    <a href={`/properties/${id}`} target="_blank" rel="noreferrer" className="font-medium hover:text-brand-600">
      {p ? p.title : id.slice(0, 8)}
      {p && <span className="font-normal text-slate-500"> · ${p.nightly_price.toFixed(0)} · ★{p.rating ?? "new"}</span>}
    </a>
  );
}

const SEV_TONE: Record<string, "green" | "yellow" | "red" | "gray"> = { LOW: "green", MEDIUM: "yellow", HIGH: "red" };

export function AgentCard({ agent, opinion, reflection, vote, answers, timedOut, rejected, challenged, props }: {
  agent: string; opinion?: Opinion; reflection?: { outcome: string; note?: string }; vote?: Vote;
  answers?: { challenge_id: string; answer: string }[]; timedOut?: string; rejected?: string; challenged: boolean;
  props: Record<string, PropertyInfo>;
}) {
  const state = rejected ? <Badge tone="red">output rejected</Badge>
    : timedOut ? <Badge tone="red">timed out</Badge>
    : vote ? <Badge tone="blue">voted {vote.choice}</Badge>
    : opinion ? <Badge tone="green">published</Badge>
    : <Badge tone="yellow">thinking…</Badge>;
  return (
    <section className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <header className="flex items-start justify-between gap-2">
        <div>
          <h3 className="font-semibold">{AGENT_LABEL[agent]}</h3>
          <p className="text-xs text-slate-500">{AGENT_ROLE[agent]}</p>
        </div>
        {state}
      </header>
      {rejected && <p className="rounded bg-red-50 p-2 text-xs text-red-700">Harness rejected: {rejected}</p>}
      {timedOut && !opinion && <p className="rounded bg-red-50 p-2 text-xs text-red-700">{timedOut}</p>}
      {opinion && !rejected && (
        <div>
          <p className="mb-1 text-xs font-medium uppercase tracking-wide text-slate-400">
            Round 0 · top 3 · confidence {opinion.confidence.toFixed(2)} · {opinion.agent_version}
          </p>
          <ol className="space-y-1.5 text-sm">
            {opinion.ranking.slice(0, 3).map((r, i) => (
              <li key={r.property_id} className="leading-snug">
                <span className="mr-1 text-slate-400">{i + 1}.</span><PropName id={r.property_id} props={props} />
                <span className="ml-1 text-xs text-slate-500">score {r.score.toFixed(2)}</span>
                {r.severity && <span className="ml-1"><Badge tone={SEV_TONE[r.severity] ?? "gray"}>risk {r.severity}</Badge></span>}
                {r.hidden_gem && <span className="ml-1"><Badge tone="blue">hidden gem</Badge></span>}
                {i === 0 && <p className="text-xs text-slate-500">{r.reasons.slice(0, 2).join(" · ")}</p>}
              </li>
            ))}
            {opinion.ranking.length === 0 && <li className="text-slate-400">no candidate passed its filters</li>}
          </ol>
          {reflection && (
            <p className="mt-2 text-xs text-slate-500">
              Reflection: <Badge tone={reflection.outcome === "REVISED" ? "yellow" : "gray"}>{reflection.outcome}</Badge>
              {reflection.note && <> {reflection.note}</>}
            </p>
          )}
        </div>
      )}
      {challenged && !answers && opinion && !vote && <p className="text-xs text-amber-700">Challenged: answering…</p>}
      {answers && answers.length > 0 && (
        <div>
          <p className="mb-1 text-xs font-medium uppercase tracking-wide text-slate-400">Round 2 · answers</p>
          {answers.map((a) => <p key={a.challenge_id} className="text-xs text-slate-600"><b>{a.challenge_id}:</b> {a.answer}</p>)}
        </div>
      )}
      {vote && (
        <div className="rounded-lg bg-slate-50 p-2 text-sm">
          <b>{vote.choice}</b>{vote.property_id && <> → <PropName id={vote.property_id} props={props} /></>}
          <p className="text-xs text-slate-500">{vote.reason}</p>
        </div>
      )}
    </section>
  );
}

const STEP_TONE: Record<string, "green" | "yellow" | "red" | "gray" | "blue"> = {
  DONE: "green", RUNNING: "blue", FAILED: "red", SKIPPED: "yellow", PENDING: "gray",
};

export function PlanList({ plan }: { plan?: Plan }) {
  if (!plan) return <p className="text-sm text-slate-400">Waiting for the chair's plan…</p>;
  return (
    <div>
      <ol className="space-y-2">
        {plan.steps.map((s) => (
          <li key={s.step_no} className="text-sm">
            <div className="flex items-center justify-between gap-2">
              <span><span className="text-slate-400">{s.step_no}.</span> {s.name}</span>
              <Badge tone={STEP_TONE[s.status]}>{s.status.toLowerCase()}</Badge>
            </div>
            <p className="text-xs text-slate-500">{s.agent}{s.note ? ` · ${s.note}` : ""}</p>
          </li>
        ))}
      </ol>
      {plan.revisions.length > 0 && (
        <div className="mt-3 border-t pt-2">
          <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Plan changes</p>
          {plan.revisions.map((r, i) => <p key={i} className="text-xs text-amber-700">{r.change}: {r.reason}</p>)}
        </div>
      )}
    </div>
  );
}

export function ChallengeList({ challenges, props }: { challenges: Challenge[]; props: Record<string, PropertyInfo> }) {
  const tone = { FAIRNESS: "blue", DEFEND: "red", EXPLAIN: "yellow" } as const;
  return (
    <ul className="space-y-2">
      {challenges.map((c) => (
        <li key={c.challenge_id} className="text-sm">
          <Badge tone={tone[c.kind]}>{c.kind}</Badge> <b>{c.challenge_id} → {AGENT_LABEL[c.to_agent]}</b>
          <p className="text-slate-600">{c.question}</p>
          <p className="text-xs text-slate-400">about {c.about_property_ids.map((p, i) => (
            <span key={p}>{i > 0 && ", "}<PropName id={p} props={props} /></span>))}</p>
        </li>
      ))}
    </ul>
  );
}

export function Meter({ value, label }: { value: number; label: ReactNode }) {
  const pct = Math.round(value * 100);
  const color = value >= 0.4 ? "bg-red-500" : value >= 0.2 ? "bg-amber-500" : "bg-emerald-500";
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs text-slate-500"><span>{label}</span><span>{pct}%</span></div>
      <div className="h-2 rounded-full bg-slate-100"><div className={`h-2 rounded-full ${color}`} style={{ width: `${pct}%` }} /></div>
    </div>
  );
}
