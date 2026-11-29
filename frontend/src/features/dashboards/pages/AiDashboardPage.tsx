import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { ErrorBanner, PageHeader } from "../../../shared/ui";
import { Bars, ChartCard, Empty, fmtNum, fmtPct, getJson, Stat } from "../charts";

interface Summary { n: number; p50: number | null; p95: number | null; mean: number | null }
interface AiDash {
  tasks: number; status_counts: Record<string, number>; outcomes: Record<string, number>;
  agent_timeline_s: Record<string, Summary>; disagreement: Summary & { values: number[] }; challenges: Summary;
  votes: Record<string, number>; messages_by_kind: Record<string, number>; dissent_rate: number | null;
  missing_agents: Record<string, number>; approvals: Record<string, number>; parser_methods: Record<string, number>;
  benchmarks: { configuration: string; labels: string; matcher: string; risk: string;
    metrics: { precision_at_10: number; recall_at_10: number; mean_rank: number; n: number } }[];
  recent: { task_id: string; trace_id: string; status: string; outcome: string | null; created_at: string }[];
}

const ORDER = ["opinion:matcher", "opinion:risk", "opinion:fairness", "challenge", "vote", "verdict", "explanation"];
const CONFIGS = ["baseline", "single_agent", "debate_no_auditor", "debate_full"];
const toRows = (o: Record<string, number>, k = "name") => Object.entries(o).map(([name, n]) => ({ [k]: name, n }));

export default function AiDashboardPage() {
  const q = useQuery({ queryKey: ["dash-ai"], queryFn: () => getJson<AiDash>("/analytics/ai"), refetchInterval: 10_000 });
  const d = q.data;
  const timeline = d ? ORDER.filter((k) => d.agent_timeline_s[k]).map((k) => ({
    step: k.replace("opinion:", "opinion · "), p50: d.agent_timeline_s[k].p50, p95: d.agent_timeline_s[k].p95 })) : [];
  const hist = d ? Array.from({ length: 10 }, (_, i) => ({
    bucket: `${(i / 10).toFixed(1)}–${((i + 1) / 10).toFixed(1)}`,
    debates: d.disagreement.values.filter((v) => Math.min(9, Math.floor(v * 10)) === i).length })) : [];
  const bench = d ? d.benchmarks.filter((b) => b.matcher === "matcher-v1" && b.risk === "risk-rules-v1"
    && ["labeler_A", "labeler_A_full", "labeler_LLM"].includes(b.labels)) : [];
  const labelSets = [...new Set(bench.map((b) => b.labels))];
  return (
    <div>
      <PageHeader title="AI metrics" subtitle={d ? `Last ${d.tasks} debates · live from ai_tasks, debate_messages and benchmark_runs` : undefined} />
      <ErrorBanner error={q.error} />
      {d && <>
        <div className="mb-4 grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Stat label="Debates" value={d.tasks} hint={Object.entries(d.outcomes).map(([k, v]) => `${k.toLowerCase().replace(/_/g, " ")} ${v}`).join(" · ")} />
          <Stat label="Dissent rate" value={fmtPct(d.dissent_rate)} hint="results with at least one dissenting agent" />
          <Stat label="Median disagreement" value={fmtNum(d.disagreement.p50, 2)} hint="1 − mean top-5 overlap" />
          <Stat label="Challenges per debate" value={fmtNum(d.challenges.mean, 1)} hint={`p95 ${fmtNum(d.challenges.p95, 0)}`} />
          <Stat label="Time to verdict" value={d.agent_timeline_s.verdict ? `${fmtNum(d.agent_timeline_s.verdict.p50, 1)} s` : "–"} hint="p50 from the request" />
          <Stat label="Missing agents" value={Object.values(d.missing_agents).reduce((a, b) => a + b, 0)}
            hint={Object.entries(d.missing_agents).map(([k, v]) => `${k} ${v}`).join(" · ") || "none"} />
        </div>
        <div className="grid gap-4 lg:grid-cols-2">
          <ChartCard title="Agent publication timeline" subtitle="seconds from the guest's request (p50 and p95)"
            table={{ columns: ["step", "p50 s", "p95 s"], rows: timeline.map((t) => [t.step, t.p50, t.p95]) }}>
            <Bars data={timeline} x="step" layout="vertical" series={[{ key: "p50", name: "p50" }, { key: "p95", name: "p95" }]} unit=" s" />
          </ChartCard>
          <ChartCard title="Disagreement size" subtitle="how many debates fell in each disagreement band"
            table={{ columns: ["band", "debates"], rows: hist.map((h) => [h.bucket, h.debates]) }}>
            <Bars data={hist} x="bucket" series={[{ key: "debates", name: "debates" }]} />
          </ChartCard>
          <ChartCard title="Votes in round 2">
            {Object.keys(d.votes).length ? <Bars data={toRows(d.votes, "choice")} x="choice" series={[{ key: "n", name: "votes" }]} /> : <Empty />}
          </ChartCard>
          <ChartCard title="Human approval categories" subtitle="approve as-is / edit / reject">
            {Object.keys(d.approvals).length ? <Bars data={toRows(d.approvals, "decision")} x="decision" series={[{ key: "n", name: "decisions" }]} /> : <Empty />}
          </ChartCard>
        </div>
        <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="text-sm font-semibold">Benchmark (PDF 7.3.1): precision@10 / recall@10 / mean rank of the top pick</h3>
          <p className="mb-2 text-xs text-slate-500">Latest run per configuration and label set, active versions (matcher-v1, risk-rules-v1).
            labeler_A = human (R01–R06); labeler_A_full = human + rule-completed (not human); labeler_LLM = LLM labels (not human).</p>
          {bench.length ? <table className="w-full text-left text-sm tabular-nums">
            <thead className="text-xs text-slate-500"><tr><th>configuration</th>{labelSets.map((l) => <th key={l}>{l}</th>)}</tr></thead>
            <tbody>{CONFIGS.map((c) => (
              <tr key={c} className="border-t border-slate-100"><td className="py-1">{c.replace(/_/g, " ")}</td>
                {labelSets.map((l) => { const b = bench.find((x) => x.configuration === c && x.labels === l);
                  return <td key={l}>{b ? `${b.metrics.precision_at_10.toFixed(3)} / ${b.metrics.recall_at_10.toFixed(3)} / ${b.metrics.mean_rank.toFixed(2)}` : "–"}</td>; })}
              </tr>))}</tbody></table> : <Empty text="Run eval/run_benchmark.py to fill this table" />}
        </section>
        <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="mb-2 text-sm font-semibold">Recent debates</h3>
          <ul className="divide-y divide-slate-100 text-sm">{d.recent.map((t) => (
            <li key={t.task_id} className="flex justify-between py-1.5">
              <span>{new Date(t.created_at).toLocaleString()} · {t.status.toLowerCase().replace(/_/g, " ")}{t.outcome ? ` · ${t.outcome.toLowerCase().replace(/_/g, " ")}` : ""}</span>
              <Link to={`/traces/${t.trace_id}`} className="text-brand-600">trace</Link>
            </li>))}</ul>
        </section>
      </>}
    </div>
  );
}
