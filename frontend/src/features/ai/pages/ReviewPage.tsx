import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { apiGet } from "../../../shared/api";
import { Badge, Button, Card, ErrorBanner, PageHeader } from "../../../shared/ui";
import { approve, reject, type AiResult } from "../api";
import { AGENT_LABEL } from "../components";

interface Mine {
  task_id: string; trace_id: string; status: string; request_text: string; result?: AiResult;
  approval?: { decision: string; reason?: string | null; edited_property_id?: string | null };
  missing_agents?: string[]; batch?: string;
}

const money = (n?: number) => (n === undefined ? "?" : `$${n.toFixed(0)}`);

function ReviewCard({ t, index }: { t: Mine; index: number }) {
  const qc = useQueryClient();
  const r = t.result!;
  const props = r.properties ?? {};
  const [pick, setPick] = useState(r.recommended_property_id);
  const [reason, setReason] = useState("");
  const done = () => qc.invalidateQueries({ queryKey: ["ai-mine"] });
  const ok = useMutation({ mutationFn: () => approve(t.task_id, {
    edited_property_id: pick !== r.recommended_property_id ? pick : undefined, reason: reason || undefined }), onSuccess: done });
  const no = useMutation({ mutationFn: () => reject(t.task_id, reason), onSuccess: done });
  const rec = props[r.recommended_property_id];
  const editing = pick !== r.recommended_property_id;

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="text-sm"><span className="text-slate-400">#{index}</span> <b>{t.request_text}</b></p>
        <Link to={`/assistant/${t.task_id}`} target="_blank" className="text-xs text-brand-600">full debate ↗</Link>
      </div>
      <div className="mt-3 grid gap-4 md:grid-cols-[1fr_1fr]">
        <div>
          <p className="text-xs uppercase tracking-wide text-slate-400">Recommendation · {r.outcome.replace(/_/g, " ").toLowerCase()}</p>
          <a href={`/properties/${r.recommended_property_id}`} target="_blank" rel="noreferrer" className="text-base font-semibold hover:text-brand-600">
            {rec?.title}</a>
          <p className="text-sm text-slate-600">{rec?.city} · {money(rec?.nightly_price)}/night · ★{rec?.rating ?? "new"} ({rec?.review_count} reviews) · sleeps {rec?.capacity}</p>
          <p className="mt-2 text-sm leading-relaxed">{r.explanation_text}</p>
          {r.risks.some((x) => !x.startsWith("no risk")) && <p className="mt-1 text-xs text-amber-700">Risks: {r.risks.join("; ")}</p>}
          {r.dissent.length > 0 && <p className="mt-1 text-xs text-slate-500">Disagreed: {r.dissent.map((d) =>
            `${AGENT_LABEL[d.agent]} preferred ${props[d.preferred_property_id]?.title ?? "another home"}`).join("; ")}</p>}
          {(r.missing_agents ?? []).length > 0 && <p className="mt-1 text-xs text-red-600">Missing: {r.missing_agents.join(", ")}</p>}
        </div>
        <div>
          <p className="text-xs uppercase tracking-wide text-slate-400">Other options (top 10)</p>
          <ol className="mt-1 space-y-0.5 text-xs text-slate-600">
            {r.top10.slice(1, 6).map((id, i) => (
              <li key={id}>{i + 2}. <a href={`/properties/${id}`} target="_blank" rel="noreferrer" className="hover:text-brand-600">
                {props[id]?.title}</a> · {money(props[id]?.nightly_price)} · ★{props[id]?.rating ?? "new"} ({props[id]?.review_count})</li>
            ))}
          </ol>
        </div>
      </div>
      {t.approval?.decision ? (
        <p className="mt-3 text-sm"><Badge tone={t.approval.decision === "REJECTED" ? "red" : "green"}>{t.approval.decision}</Badge>{" "}
          {t.approval.edited_property_id && <>→ {props[t.approval.edited_property_id]?.title} </>}
          <span className="text-slate-500">{t.approval.reason}</span></p>
      ) : (
        <div className="mt-3 flex flex-wrap items-end gap-2 border-t pt-3">
          <label className="text-xs">Home<br />
            <select value={pick} onChange={(e) => setPick(e.target.value)} className="mt-1 w-64 rounded border border-slate-300 p-1.5 text-sm">
              {r.top10.map((id, i) => <option key={id} value={id}>{i === 0 ? "★ " : `${i + 1}. `}{props[id]?.title} — {money(props[id]?.nightly_price)}</option>)}
            </select></label>
          <label className="grow text-xs">Reason (required for edit and reject)<br />
            <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500}
              className="mt-1 w-full rounded border border-slate-300 p-1.5 text-sm" placeholder="why?" /></label>
          <Button loading={ok.isPending} disabled={editing && reason.trim().length < 3} onClick={() => ok.mutate()}>
            {editing ? "Approve edit" : "Approve as-is"}</Button>
          <Button variant="secondary" loading={no.isPending} disabled={reason.trim().length < 3} onClick={() => no.mutate()}>Reject</Button>
          <ErrorBanner error={ok.error ?? no.error} />
        </div>
      )}
    </Card>
  );
}

/** Human-in-the-loop study (PDF 7.3.2): review AI recommendations one by one. */
export default function ReviewPage() {
  const [batch, setBatch] = useState("hitl-1");
  const q = useQuery({ queryKey: ["ai-mine"], queryFn: () => apiGet<Mine[]>("/ai/mine", { limit: 200 }) });
  const all = (q.data ?? []).filter((t) => t.result && (!batch || t.batch === batch));
  const open = all.filter((t) => !t.approval?.decision);
  const decided = all.length - open.length;
  const counts = all.reduce<Record<string, number>>((a, t) => {
    if (t.approval?.decision) a[t.approval.decision] = (a[t.approval.decision] ?? 0) + 1; return a; }, {});
  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader title="Review AI recommendations"
        subtitle="Human-in-the-loop study (PDF 7.3.2): approve as-is, edit (pick another home and say why), or reject with a reason."
        actions={<label className="text-xs">batch <input value={batch} onChange={(e) => setBatch(e.target.value)}
          className="ml-1 w-24 rounded border border-slate-300 p-1 text-sm" /></label>} />
      <Card className="mb-4">
        <p className="text-sm"><b>{decided}</b> of {all.length} reviewed
          {Object.entries(counts).map(([k, n]) => <span key={k} className="ml-3"><Badge tone={k === "REJECTED" ? "red" : "green"}>{k} {n}</Badge></span>)}
          {all.length > 0 && <span className="ml-3 text-slate-500">approval rate (as-is) {Math.round(100 * (counts.APPROVED ?? 0) / Math.max(1, decided))}%</span>}
        </p>
        <div className="mt-2 h-2 rounded-full bg-slate-100"><div className="h-2 rounded-full bg-emerald-500"
          style={{ width: `${(100 * decided) / Math.max(1, all.length)}%` }} /></div>
      </Card>
      <ErrorBanner error={q.error} />
      <div className="space-y-4">
        {open.map((t, i) => <ReviewCard key={t.task_id} t={t} index={decided + i + 1} />)}
        {open.length === 0 && all.length > 0 && <p className="text-center text-sm text-slate-500">All reviewed. Thank you!</p>}
        {all.length === 0 && !q.isLoading && <p className="text-sm text-slate-500">No recommendations in batch "{batch}" yet.</p>}
      </div>
    </div>
  );
}
