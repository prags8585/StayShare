import { useQuery } from "@tanstack/react-query";
import { Fragment, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { Badge, ErrorBanner, PageHeader } from "../../../shared/ui";
import { SERIES, Stat, getJson } from "../charts";

interface Entry {
  at: string; t_ms: number; source: "kafka" | "service" | "dlq"; service: string; label: string; status: string;
  latency_ms?: number | null; error?: string | null; topic?: string; partition?: number; offset?: number;
  replay: boolean; gap_s?: number; payload?: Record<string, unknown>; details?: Record<string, unknown>;
}
interface Trace {
  trace_id: string; entries: Entry[]; services: string[]; duration_ms: number; span_ms: number; replayed_steps: number;
  events: number; steps: number; errors: number; ai_task: { task_id: string; status: string } | null;
}

// scale = the request's duration; a step that started before the trace's first record is clipped at 0
const TONE: Record<string, "green" | "yellow" | "red" | "gray" | "blue"> = {
  OK: "green", EVENT: "blue", PUBLISHED: "blue", RETRY: "yellow", DUPLICATE_SKIPPED: "gray", ERROR: "red", DLQ: "red",
  TIMEOUT: "red",
};

export default function TraceDetailPage() {
  const { traceId = "" } = useParams();
  const [showReplay, setShowReplay] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const q = useQuery({ queryKey: ["trace", traceId], queryFn: () => getJson<Trace>(`/analytics/traces/${traceId}`), refetchInterval: 5_000 });
  const t = q.data;
  const rows = t ? t.entries.filter((e) => showReplay || !e.replay) : [];
  const scale = Math.max(1, t?.duration_ms ?? 1);
  return (
    <div>
      <PageHeader title="Trace" subtitle={traceId} actions={<Link to="/traces" className="text-sm text-brand-600">all traces</Link>} />
      <ErrorBanner error={q.error} />
      {t && <>
        <div className="mb-4 grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
          <Stat label="Request duration" value={t.duration_ms < 1000 ? `${t.duration_ms.toFixed(0)} ms` : `${(t.duration_ms / 1000).toFixed(2)} s`}
            hint="first to last step of the request" />
          <Stat label="Services" value={t.services.length} hint={t.services.slice(0, 4).join(", ") + (t.services.length > 4 ? "…" : "")} />
          <Stat label="Kafka events" value={t.events} />
          <Stat label="Service steps" value={t.steps} hint={t.replayed_steps ? `${t.replayed_steps} later replays hidden` : undefined} />
          <Stat label="Errors / retries / DLQ" value={t.errors} />
        </div>
        {t.ai_task && <p className="mb-3 text-sm">This trace is an AI debate: <Link to={`/assistant/${t.ai_task.task_id}`} className="text-brand-600">open the live debate</Link> ({t.ai_task.status.toLowerCase().replace(/_/g, " ")})</p>}
        {t.replayed_steps > 0 && <label className="mb-2 flex items-center gap-2 text-xs text-slate-600">
          <input type="checkbox" checked={showReplay} onChange={(e) => setShowReplay(e.target.checked)} />
          show {t.replayed_steps} step(s) recorded later (a restarted consumer group re-reading old events)</label>}
        <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-slate-500"><tr><th className="w-20">+ms</th><th>service</th><th>step / event</th><th>status</th><th className="w-1/4">timeline</th></tr></thead>
            <tbody>{rows.map((e, i) => (
              <Fragment key={i}>
                <tr onClick={() => setOpen(open === i ? null : i)}
                  className={`cursor-pointer border-t border-slate-100 align-top hover:bg-slate-50 ${e.replay ? "opacity-60" : ""}`}>
                  <td className="py-1.5 tabular-nums text-xs text-slate-500">{e.replay ? `+${((e.t_ms) / 3.6e6).toFixed(1)} h` : e.t_ms.toFixed(1)}</td>
                  <td className="text-xs" title={e.service}>{/^(guest|host):/.test(e.service) ? `${e.service.slice(0, 14)}…` : e.service.replace("service:", "")}</td>
                  <td>{e.label}{e.topic && <span className="ml-1 text-xs text-slate-400">{e.topic}[{e.partition}]@{e.offset}</span>}
                    {e.error && <p className="text-xs text-red-700">{e.error}</p>}</td>
                  <td><Badge tone={TONE[e.status] ?? "gray"}>{e.status}</Badge>{e.latency_ms != null && <span className="ml-1 text-xs tabular-nums text-slate-500">{e.latency_ms.toFixed(1)} ms</span>}</td>
                  <td>{!e.replay && <div className="relative h-2 rounded bg-slate-100">
                    {/* a step is recorded when it ENDS: draw it from (end - latency) to end */}
                    <div className="absolute h-2 rounded" style={{ left: `${(100 * Math.max(0, e.t_ms - (e.latency_ms ?? 0))) / scale}%`,
                      width: `${Math.max(1.5, (100 * Math.min(e.latency_ms ?? 0, e.t_ms)) / scale)}%`, background: e.status === "EVENT" ? SERIES[0] : SERIES[2] }} /></div>}</td>
                </tr>
                {open === i && (e.payload || e.details) && <tr><td /><td colSpan={4}>
                  <pre className="mb-2 max-h-48 overflow-auto rounded bg-slate-50 p-2 text-xs">{JSON.stringify(e.payload ?? e.details, null, 1)}</pre></td></tr>}
              </Fragment>
            ))}</tbody>
          </table>
        </section>
      </>}
    </div>
  );
}
