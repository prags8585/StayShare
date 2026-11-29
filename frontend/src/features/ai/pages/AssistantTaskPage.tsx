import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { Badge, Button, Card, ErrorBanner, PageHeader } from "../../../shared/ui";
import { approve, getTask, reject, useDebateStream, type AiResult, type CoachTip, type DebateState } from "../api";
import {
  AGENT_LABEL, AGENTS, AgentCard, ChallengeList, Meter, PlanList, PropName, usePropertyTitles,
} from "../components";

const STATUS_TONE: Record<string, "green" | "yellow" | "red" | "gray" | "blue"> = {
  AWAITING_APPROVAL: "blue", APPROVED: "green", EDITED: "green", REJECTED: "red", FAILED: "red", TIMED_OUT: "red",
};

function Countdown({ until }: { until?: string | null }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = window.setInterval(() => setNow(Date.now()), 500); return () => window.clearInterval(t); }, []);
  if (!until) return null;
  const s = Math.max(0, Math.round((Date.parse(until) - now) / 1000));
  return <span className="text-xs text-slate-500">deadline in {s}s</span>;
}

function Coach({ tips, title }: { tips?: CoachTip[]; title: string }) {
  if (!tips || tips.length === 0) return null;
  return (
    <div className="mt-3 rounded-lg bg-sky-50 p-3 text-sm">
      <p className="font-medium text-sky-900">Travel Coach: {title}</p>
      <ul className="mt-1 list-disc pl-5 text-sky-900">
        {tips.map((t) => <li key={t.text}>{t.text} <span className="text-xs text-sky-700">→ {t.matches} home(s) would match everything</span></li>)}
      </ul>
    </div>
  );
}

function Requirements({ s }: { s: DebateState }) {
  const r = s.requirements;
  if (!r) return <p className="text-sm text-slate-400">Parsing your request…</p>;
  const chips = [
    r.city, r.check_in && `${r.check_in} → ${r.check_out}`, r.guests && `${r.guests} guest(s)`,
    r.max_nightly_price && `≤ $${r.max_nightly_price}/night`, r.min_rating && `★ ${r.min_rating}+`,
    ...(r.required_amenities ?? []), ...(r.property_types ?? []).map((t) => t.toLowerCase()), r.purpose,
  ].filter(Boolean) as string[];
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {chips.map((c) => <Badge key={c}>{c}</Badge>)}
      {s.parserMethod && <span className="text-xs text-slate-400">parsed by {s.parserMethod}</span>}
      {s.candidates !== undefined && <span className="text-xs text-slate-400">· {s.candidates} candidates</span>}
    </div>
  );
}

function Approval({ taskId, result }: { taskId: string; result: AiResult }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [pick, setPick] = useState(result.recommended_property_id);
  const [reason, setReason] = useState("");
  const props = result.properties;
  const book = (id: string) => navigate(`/properties/${id}?check_in=${result.check_in ?? ""}&check_out=${result.check_out ?? ""}`);
  const ok = useMutation({
    mutationFn: () => approve(taskId, { edited_property_id: pick !== result.recommended_property_id ? pick : undefined,
      reason: reason || undefined }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ai-task", taskId] }),
  });
  const no = useMutation({
    mutationFn: () => reject(taskId, reason),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ai-task", taskId] }),
  });
  if (result.approval?.decision) {
    const chosen = result.approval.edited_property_id ?? result.recommended_property_id;
    return (
      <Card title="Your decision">
        <p className="text-sm"><Badge tone={result.approval.decision === "REJECTED" ? "red" : "green"}>
          {result.approval.decision}</Badge> {result.approval.reason}</p>
        {result.approval.decision !== "REJECTED" && (
          <Button className="mt-3" onClick={() => book(chosen)}>Book {props[chosen]?.title ?? "this home"}</Button>
        )}
      </Card>
    );
  }
  return (
    <Card title="Your decision (human in the loop)">
      <p className="mb-3 text-sm text-slate-500">The assistant never books for you. Approve to open the booking form,
        pick another home from the top 10 (edit), or reject with a reason. Your answer is stored as feedback.</p>
      <label className="block text-sm">
        <span className="font-medium">Home</span>
        <select value={pick} onChange={(e) => setPick(e.target.value)}
          className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm">
          {result.top10.map((id, i) => (
            <option key={id} value={id}>{i === 0 ? "★ " : ""}{props[id]?.title ?? id.slice(0, 8)} — ${props[id]?.nightly_price?.toFixed(0)}</option>
          ))}
        </select>
      </label>
      <label className="mt-3 block text-sm">
        <span className="font-medium">Reason (required to reject)</span>
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500}
          className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm" placeholder="e.g. too far from downtown" />
      </label>
      <ErrorBanner error={ok.error ?? no.error} />
      <div className="mt-3 flex gap-2">
        <Button loading={ok.isPending} onClick={() => ok.mutate()}>
          {pick === result.recommended_property_id ? "Approve" : "Approve my edit"}
        </Button>
        <Button variant="secondary" loading={no.isPending} disabled={reason.trim().length < 3} onClick={() => no.mutate()}>
          Reject
        </Button>
      </div>
    </Card>
  );
}

export default function AssistantTaskPage() {
  const { taskId = "" } = useParams();
  const s = useDebateStream(taskId);
  const task = useQuery({ queryKey: ["ai-task", taskId], queryFn: () => getTask(taskId), refetchInterval: (q) =>
    ["AWAITING_APPROVAL", "APPROVED", "EDITED", "REJECTED", "FAILED", "TIMED_OUT"].includes(q.state.data?.status ?? "")
      ? false : 3000 });
  const result = s.result && task.data ? { ...s.result, approval: (task.data as unknown as { approval?: AiResult["approval"] })
    .approval ?? s.result.approval } : s.result;
  const status = task.data && ["APPROVED", "EDITED", "REJECTED"].includes(task.data.status) ? task.data.status
    : s.status ?? task.data?.status;
  const ids = [...Object.values(s.opinions).flatMap((o) => o.ranking.slice(0, 3).map((r) => r.property_id)),
    ...Object.values(s.votes).map((v) => v.property_id), ...s.challenges.flatMap((c) => c.about_property_ids),
    s.verdict?.recommended_property_id, s.verdict?.rejected_alternative.property_id];
  const props = usePropertyTitles(ids, result?.properties ?? {});
  const timedOut = (a: string) => s.timeouts.find((t) => t.agent === a && t.round === "0")?.reason;
  const rejected = (a: string) => s.rejected.find((t) => t.agent === a)?.reason;
  const v = s.verdict ?? result;

  return (
    <div>
      <PageHeader title="Live debate" subtitle={task.data?.request_text}
        actions={<div className="flex items-center gap-2">
          <Badge tone={s.connected ? "green" : "yellow"}>{s.connected ? "live" : "reconnecting"}</Badge>
          {status && <Badge tone={STATUS_TONE[status] ?? "gray"}>{status.replace("_", " ").toLowerCase()}</Badge>}
          <Countdown until={s.deadlineAt} />
        </div>} />
      <ErrorBanner error={task.error} />
      {(s.failure || task.data?.failure) && (
        <div className="mb-4 rounded-lg bg-red-50 p-3 text-sm text-red-700">{s.failure ?? task.data?.failure}
          <Coach tips={task.data?.coach} title="what you could change" /></div>
      )}
      <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
        <div className="space-y-4">
          <Card title="1 · What we understood"><Requirements s={s} /></Card>

          <div>
            <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">2 · Independent opinions → challenges → votes</h2>
            <div className="grid gap-3 md:grid-cols-3">
              {AGENTS.map((a) => (
                <AgentCard key={a} agent={a} opinion={s.opinions[a]} reflection={s.reflections[a]} vote={s.votes[a]}
                  answers={s.responses[a]} timedOut={timedOut(a)} rejected={rejected(a)} props={props}
                  challenged={s.challenges.some((c) => c.to_agent === a)} />
              ))}
            </div>
          </div>

          {s.disagreement && (
            <Card title="3 · Where they disagree (chair, round 1)">
              <Meter value={s.disagreement.value} label="disagreement = 1 − mean pairwise overlap of the top-5 lists" />
              <div className="mt-3 grid gap-1 text-sm">
                {Object.entries(s.disagreement.top1_by_agent).map(([a, id]) => (
                  <p key={a}><span className="text-slate-500">{AGENT_LABEL[a]} top pick:</span> <PropName id={id} props={props} /></p>
                ))}
              </div>
              {s.challenges.length > 0 && <div className="mt-4"><ChallengeList challenges={s.challenges} props={props} /></div>}
            </Card>
          )}

          {v && (
            <Card title="4 · Verdict">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={v.outcome === "CONSENSUS" ? "green" : v.outcome === "PARTIAL" ? "red" : "yellow"}>{v.outcome}</Badge>
                <span className="text-sm">confidence {v.confidence?.toFixed(2)}</span>
              </div>
              <p className="mt-2 text-lg"><PropName id={v.recommended_property_id} props={props} /></p>
              <p className="mt-1 text-xs text-slate-500">Rule: {v.decision_rule}</p>
              <div className="mt-3 grid gap-3 md:grid-cols-2">
                <div>
                  <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Votes</p>
                  {Object.entries(v.vote_tally).map(([id, n]) => <p key={id} className="text-sm">{n} × <PropName id={id} props={props} /></p>)}
                  {Object.keys(v.vote_tally).length === 0 && <p className="text-sm text-slate-400">no votes</p>}
                </div>
                <div>
                  <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Rejected alternative</p>
                  <p className="text-sm"><PropName id={v.rejected_alternative.property_id} props={props} /></p>
                  <p className="text-xs text-slate-500">{v.rejected_alternative.why_lower}</p>
                </div>
              </div>
              {v.dissent.length > 0 && (
                <div className="mt-3">
                  <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Dissent (not hidden)</p>
                  {v.dissent.map((d) => (
                    <p key={d.agent} className="text-sm"><b>{AGENT_LABEL[d.agent]}</b> preferred <PropName id={d.preferred_property_id} props={props} />
                      <span className="text-xs text-slate-500"> — {d.reason}</span></p>
                  ))}
                </div>
              )}
              {v.risks.length > 0 && <p className="mt-3 text-sm"><span className="text-slate-500">Remaining risks:</span> {v.risks.join("; ")}</p>}
              <Coach tips={result?.coach} title="no home matches everything you asked for; you could" />
              {v.missing_agents.length > 0 && (
                <p className="mt-2 rounded bg-amber-50 p-2 text-sm text-amber-800">
                  Limitation: {v.missing_agents.map((a) => AGENT_LABEL[a] ?? a).join(", ")} did not take part (timeout or rejected output).
                </p>
              )}
            </Card>
          )}

          {(s.explanation || result) && (
            <Card title="5 · Why (explanation)">
              <p className="text-sm leading-relaxed">{result?.explanation_text ?? s.explanation?.explanation_text}</p>
              <p className="mt-2 text-xs text-slate-400">Generated text ({s.explanation?.method ?? "llm/template"}). The
                numbers below are measured from the records, not generated.</p>
              {result?.measured_evidence && result.measured_evidence.length > 0 && (
                <table className="mt-2 w-full text-left text-xs">
                  <thead className="text-slate-400"><tr><th>role</th><th>home</th><th>$/night</th><th>rating</th><th>match</th><th>risk</th><th>votes</th></tr></thead>
                  <tbody>{result.measured_evidence.map((e) => {
                    const x = e as Record<string, string | number | null>;
                    return <tr key={String(x.property_id)} className="border-t"><td>{String(x.role).replace("_", " ")}</td><td>{x.title}</td>
                      <td>{x.nightly_price}</td><td>{x.rating ?? "new"} ({x.review_count})</td>
                      <td>{typeof x.match_score === "number" ? x.match_score.toFixed(2) : "–"}</td><td>{x.risk_severity}</td><td>{x.votes}</td></tr>;
                  })}</tbody>
                </table>
              )}
            </Card>
          )}

          {result && status && <Approval taskId={taskId} result={result} />}
        </div>

        <aside className="space-y-4">
          <Card title="Chair's plan"><PlanList plan={s.plan ?? task.data?.plan ?? undefined} /></Card>
          <Card title="Event timeline">
            <ol className="max-h-96 space-y-1 overflow-y-auto text-xs">
              {s.timeline.map((e, i) => (
                <li key={i} className={e.type === "timeout" || e.type === "rejected_output" ? "text-red-700" : ""}>
                  <span className="text-slate-400">{new Date(e.at).toLocaleTimeString()}</span>{" "}
                  {e.agent && <b>{e.agent}</b>} {e.text}
                </li>
              ))}
            </ol>
            {task.data && <p className="mt-3 break-all text-xs text-slate-400">trace{" "}
              <Link to={`/traces/${task.data.trace_id}`} className="hover:text-brand-600">{task.data.trace_id}</Link></p>}
          </Card>
        </aside>
      </div>
    </div>
  );
}
