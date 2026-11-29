import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { Badge, Button, Card, ErrorBanner, PageHeader } from "../../../shared/ui";
import { getJson } from "../charts";

interface Recent { trace_id: string; first: string; last: string; events: number; types: string[] }
const KINDS = [["", "all"], ["booking", "bookings"], ["ai", "AI debates"], ["message", "messages"], ["review", "reviews"],
  ["property", "properties"], ["dlq", "dead letters"]] as const;

export default function TraceSearchPage() {
  const navigate = useNavigate();
  const [id, setId] = useState("");
  const [kind, setKind] = useState("");
  const q = useQuery({ queryKey: ["traces", kind], refetchInterval: 10_000,
    queryFn: () => getJson<Recent[]>("/analytics/traces", { limit: 30, ...(kind ? { kind } : {}) }) });
  const go = (e: FormEvent) => { e.preventDefault(); if (id.trim()) navigate(`/traces/${id.trim()}`); };
  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader title="Trace explorer" subtitle="Follow one request across services and Kafka: paste a trace_id (every response carries it in X-Trace-Id)" />
      <Card>
        <form onSubmit={go} className="flex gap-2">
          <input value={id} onChange={(e) => setId(e.target.value)} placeholder="trace_id, e.g. 4f2caf6f-0f3c-2c8f-…"
            className="grow rounded-lg border border-slate-300 p-2 font-mono text-sm" />
          <Button type="submit" disabled={!id.trim()}>Open</Button>
        </form>
      </Card>
      <div className="my-4 flex flex-wrap gap-2">
        {KINDS.map(([k, label]) => (
          <button key={k} onClick={() => setKind(k)}
            className={`rounded-full px-3 py-1 text-xs ${kind === k ? "bg-slate-900 text-white" : "border border-slate-300 text-slate-600"}`}>{label}</button>
        ))}
      </div>
      <ErrorBanner error={q.error} />
      <Card title="Recent traces">
        <ul className="divide-y divide-slate-100 text-sm">
          {(q.data ?? []).map((t) => (
            <li key={t.trace_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <Link to={`/traces/${t.trace_id}`} className="font-mono text-xs text-brand-600">{t.trace_id}</Link>
              <span className="flex flex-wrap gap-1">{t.types.slice(0, 4).map((x) => <Badge key={x}>{x}</Badge>)}
                {t.types.length > 4 && <Badge>+{t.types.length - 4}</Badge>}</span>
              <span className="text-xs text-slate-500">{new Date(t.last).toLocaleString()} · {t.events} events</span>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
