import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { Badge, ErrorBanner, PageHeader } from "../../../shared/ui";
import { Bars, ChartCard, Empty, fmtNum, getJson, Lines, Stat } from "../charts";

interface Summary { n: number; p50: number | null; p95: number | null; mean: number | null }
interface Platform {
  events_by_topic: { topic: string; count: number }[]; events_by_topic_24h: { topic: string; count: number }[];
  consumer_lag: { group: string; state: string; active: boolean; members: number; lag: number;
    partitions: { topic: string; partition: number; committed: number; end: number; lag: number }[] }[];
  consumer_lag_error: string | null; active_lag_total: number;
  throughput_per_minute: { minute: string; events: number }[];
  errors_and_retries: { service: string; status: string; count: number }[];
  dlq: { total: number; by_reason: Record<string, number>;
    recent: { original_topic: string; consumer_group: string; reason: string; error: string; timestamp: string; trace_id?: string }[] };
  rejected_envelopes: number;
  workflow_latency_s: { booking_requested_to_pending: Summary; ai_request_to_result: Summary };
  notification_latency_ms: Summary; generated_at: string;
}

export default function PlatformDashboardPage() {
  const [window24, setWindow24] = useState(false);
  const q = useQuery({ queryKey: ["dash-platform"], queryFn: () => getJson<Platform>("/analytics/platform"),
    refetchInterval: 5_000 });
  const d = q.data;
  const topics = d ? (window24 ? d.events_by_topic_24h : d.events_by_topic) : [];
  const active = d?.consumer_lag.filter((g) => g.active) ?? [];
  const stale = d?.consumer_lag.filter((g) => !g.active) ?? [];
  const errs = d ? Object.values(d.errors_and_retries.reduce<Record<string, Record<string, number | string>>>((acc, e) => {
    acc[e.service] ??= { service: e.service };
    acc[e.service][e.status] = ((acc[e.service][e.status] as number) ?? 0) + e.count; return acc; }, {})) : [];
  const errKinds = ["RETRY", "ERROR", "DLQ", "TIMEOUT"].filter((k) => errs.some((e) => e[k]));
  return (
    <div>
      <PageHeader title="Platform" subtitle={d ? `Kafka, consumers, errors and latency · refreshes every 5 s · ${new Date(d.generated_at).toLocaleTimeString()}` : undefined} />
      <ErrorBanner error={q.error} />
      {d && <>
        <div className="mb-4 grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Stat label="Events stored" value={d.events_by_topic.reduce((s, t) => s + t.count, 0).toLocaleString()} hint="event_log, all topics" />
          <Stat label="Consumer lag (live groups)" value={d.active_lag_total} hint={`${active.length} groups with members`} />
          <Stat label="Dead-letter messages" value={d.dlq.total} hint={Object.entries(d.dlq.by_reason).map(([k, v]) => `${k} ${v}`).join(" · ") || "none"} />
          <Stat label="Rejected envelopes" value={d.rejected_envelopes} hint="invalid messages sent to dlq.events" />
          <Stat label="Booking request → decision" value={d.workflow_latency_s.booking_requested_to_pending.p50 === null ? "–" : `${fmtNum(d.workflow_latency_s.booking_requested_to_pending.p50, 2)} s`}
            hint={`p50, p95 ${fmtNum(d.workflow_latency_s.booking_requested_to_pending.p95, 2)} s · n=${d.workflow_latency_s.booking_requested_to_pending.n}`} />
          <Stat label="AI request → result" value={d.workflow_latency_s.ai_request_to_result.p50 === null ? "–" : `${fmtNum(d.workflow_latency_s.ai_request_to_result.p50, 1)} s`}
            hint={`p50, p95 ${fmtNum(d.workflow_latency_s.ai_request_to_result.p95, 1)} s · n=${d.workflow_latency_s.ai_request_to_result.n}`} />
        </div>
        <div className="grid gap-4 lg:grid-cols-2">
          <ChartCard title="Events by topic" subtitle={<button className="underline" onClick={() => setWindow24(!window24)}>
            {window24 ? "last 24 hours (show all time)" : "all time (show last 24 hours)"}</button>}
            table={{ columns: ["topic", "events"], rows: topics.map((t) => [t.topic, t.count]) }}>
            <Bars data={topics} x="topic" layout="vertical" height={Math.max(200, topics.length * 22)}
              series={[{ key: "count", name: "events" }]} />
          </ChartCard>
          <div className="space-y-4">
            <ChartCard title="Throughput" subtitle="events per minute, last 60 minutes"
              table={{ columns: ["minute", "events"], rows: d.throughput_per_minute.map((t) => [t.minute, t.events]) }}>
              <Lines data={d.throughput_per_minute.map((t) => ({ ...t, time: new Date(t.minute).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) }))}
                x="time" series={[{ key: "events", name: "events/min" }]} height={180} />
            </ChartCard>
            <ChartCard title="Errors and retries by service" subtitle="trace steps, last 7 days">
              {errs.length ? <Bars data={errs as Record<string, number | string>[]} x="service" layout="vertical" stacked
                height={Math.max(160, errs.length * 26)} series={errKinds.map((k) => ({ key: k, name: k.toLowerCase() }))} />
                : <Empty text="No retries or errors in 7 days" />}
            </ChartCard>
          </div>
        </div>
        <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="text-sm font-semibold">Consumer lag per group</h3>
          <p className="mb-2 text-xs text-slate-500">lag = end offset − committed offset. Stop booking-worker and send a booking to watch it rise.
            {d.consumer_lag_error && <span className="text-red-600"> Kafka admin error: {d.consumer_lag_error}</span>}</p>
          <table className="w-full text-left text-sm tabular-nums">
            <thead className="text-xs text-slate-500"><tr><th>group</th><th>state</th><th>members</th><th>lag</th><th>busiest partition</th></tr></thead>
            <tbody>{active.map((g) => (
              <tr key={g.group} className="border-t border-slate-100">
                <td className="py-1">{g.group}</td><td><Badge tone="green">{g.state}</Badge></td><td>{g.members}</td>
                <td className={g.lag > 0 ? "font-semibold text-amber-700" : ""}>{g.lag}</td>
                <td className="text-xs text-slate-500">{g.partitions[0] ? `${g.partitions[0].topic}[${g.partitions[0].partition}] ${g.partitions[0].committed}/${g.partitions[0].end}` : "–"}</td>
              </tr>))}</tbody>
          </table>
          {stale.length > 0 && <details className="mt-2 text-xs text-slate-500">
            <summary className="cursor-pointer">{stale.length} groups without members (left by restarted containers; their lag is not a backlog)</summary>
            <ul className="mt-1 columns-2">{stale.map((g) => <li key={g.group}>{g.group}: {g.state}, lag {g.lag}</li>)}</ul></details>}
        </section>
        <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="mb-2 text-sm font-semibold">Recent dead-letter messages</h3>
          {d.dlq.recent.length ? <table className="w-full text-left text-xs">
            <thead className="text-slate-500"><tr><th>when</th><th>topic</th><th>group</th><th>reason</th><th>error</th><th>trace</th></tr></thead>
            <tbody>{d.dlq.recent.map((m, i) => (
              <tr key={i} className="border-t border-slate-100 align-top">
                <td className="py-1 pr-2">{new Date(m.timestamp).toLocaleString()}</td><td>{m.original_topic}</td><td>{m.consumer_group}</td>
                <td><Badge tone="red">{m.reason}</Badge></td><td className="max-w-md truncate" title={m.error}>{m.error}</td>
                <td>{m.trace_id ? <Link to={`/traces/${m.trace_id}`} className="text-brand-600">open</Link> : "–"}</td>
              </tr>))}</tbody></table> : <Empty text="Nothing in the dead-letter queue" />}
        </section>
      </>}
    </div>
  );
}
