// Chart building blocks for every dashboard (owner A). Colors: the dataviz reference palette, categorical slots in
// fixed order (slot 1 blue, slot 2 orange, ...), never cycled; one axis per chart; thin marks; tooltips everywhere;
// a legend whenever two or more series share a chart; text stays in text colors, not series colors.
import { useState, type ReactNode } from "react";
import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

import { apiGet } from "../../shared/api";

export const SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"];
const GRID = "#e7e6e1";
const AXIS = { fontSize: 11, fill: "#52514e" };

export const getJson = <T,>(path: string, params?: Record<string, unknown>) => apiGet<T>(path, params);

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <p className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">{value ?? "–"}</p>
      {hint && <p className="mt-0.5 text-xs text-slate-500">{hint}</p>}
    </div>
  );
}

export function ChartCard({ title, subtitle, children, table }: {
  title: string; subtitle?: ReactNode; children: ReactNode;
  table?: { columns: string[]; rows: (string | number | null)[][] };
}) {
  const [asTable, setAsTable] = useState(false);
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <header className="mb-2 flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
          {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
        </div>
        {table && (
          <button onClick={() => setAsTable(!asTable)} className="text-xs text-slate-500 hover:text-slate-900">
            {asTable ? "chart" : "table"}
          </button>
        )}
      </header>
      {asTable && table ? (
        <div className="max-h-64 overflow-auto">
          <table className="w-full text-left text-xs tabular-nums">
            <thead className="sticky top-0 bg-white text-slate-500"><tr>{table.columns.map((c) => <th key={c} className="py-1 pr-3">{c}</th>)}</tr></thead>
            <tbody>{table.rows.map((r, i) => <tr key={i} className="border-t border-slate-100">{r.map((c, j) => <td key={j} className="py-1 pr-3">{c ?? "–"}</td>)}</tr>)}</tbody>
          </table>
        </div>
      ) : children}
    </section>
  );
}

export function Empty({ text = "No data yet" }: { text?: string }) {
  return <div className="flex h-48 items-center justify-center text-sm text-slate-400">{text}</div>;
}

type Row = Record<string, string | number | null>;

/** Single- or multi-series bars on one axis. `series` order = palette slot order. */
export function Bars({ data, x, series, height = 220, stacked, layout = "horizontal", unit }: {
  data: Row[]; x: string; series: { key: string; name: string }[]; height?: number; stacked?: boolean;
  layout?: "horizontal" | "vertical"; unit?: string;
}) {
  if (!data.length) return <Empty />;
  const vertical = layout === "vertical";
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} layout={layout} margin={{ top: 4, right: 8, bottom: 0, left: vertical ? 8 : -8 }}
        barCategoryGap={vertical ? 6 : "20%"}>
        <CartesianGrid stroke={GRID} vertical={vertical} horizontal={!vertical} />
        {vertical ? <>
          <XAxis type="number" tick={AXIS} axisLine={false} tickLine={false} unit={unit} />
          <YAxis type="category" dataKey={x} tick={AXIS} width={150} axisLine={false} tickLine={false} interval={0} />
        </> : <>
          <XAxis dataKey={x} tick={AXIS} axisLine={{ stroke: GRID }} tickLine={false} minTickGap={8} />
          <YAxis tick={AXIS} axisLine={false} tickLine={false} unit={unit} allowDecimals={false} />
        </>}
        <Tooltip cursor={{ fill: "rgba(0,0,0,0.04)" }} />
        {series.length > 1 && <Legend wrapperStyle={{ fontSize: 11 }} />}
        {series.map((s, i) => (
          <Bar key={s.key} dataKey={s.key} name={s.name} fill={SERIES[i]} stackId={stacked ? "a" : undefined} maxBarSize={vertical ? 18 : 36}
            radius={stacked && i < series.length - 1 ? 0 : vertical ? [0, 4, 4, 0] : [4, 4, 0, 0]}
            stroke="#fff" strokeWidth={stacked ? 1 : 0} isAnimationActive={false} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

export function Lines({ data, x, series, height = 220, unit, domain }: {
  data: Row[]; x: string; series: { key: string; name: string }[]; height?: number; unit?: string;
  domain?: [number | "auto", number | "auto"];
}) {
  if (!data.length) return <Empty />;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: -8 }}>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey={x} tick={AXIS} axisLine={{ stroke: GRID }} tickLine={false} minTickGap={16} />
        <YAxis tick={AXIS} axisLine={false} tickLine={false} unit={unit} domain={domain ?? ["auto", "auto"]} />
        <Tooltip />
        {series.length > 1 && <Legend wrapperStyle={{ fontSize: 11 }} />}
        {series.map((s, i) => (
          <Line key={s.key} dataKey={s.key} name={s.name} stroke={SERIES[i]} strokeWidth={2}
            dot={data.length < 24 ? { r: 3, strokeWidth: 0, fill: SERIES[i] } : false} isAnimationActive={false} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

/** Funnel as horizontal bars with the step-to-step conversion written beside each step. */
export function Funnel({ steps }: { steps: { name: string; value: number }[] }) {
  const max = Math.max(1, ...steps.map((s) => s.value));
  return (
    <div className="space-y-2">
      {steps.map((s, i) => (
        <div key={s.name}>
          <div className="mb-0.5 flex justify-between text-xs text-slate-600">
            <span>{s.name}</span>
            <span className="tabular-nums text-slate-900">{s.value.toLocaleString()}
              {i > 0 && steps[i - 1].value > 0 && <span className="ml-2 text-slate-500">
                {s.value > steps[i - 1].value ? "more than the previous step (it was not tracked for the whole window)"
                  : `${Math.round((100 * s.value) / steps[i - 1].value)}% of previous`}</span>}</span>
          </div>
          <div className="h-3 rounded bg-slate-100" title={`${s.name}: ${s.value}`}>
            <div className="h-3 rounded" style={{ width: `${(100 * s.value) / max}%`, background: SERIES[0] }} />
          </div>
        </div>
      ))}
    </div>
  );
}

export const fmtPct = (x?: number | null) => (x === null || x === undefined ? "–" : `${Math.round(x * 100)}%`);
export const fmtMoney = (x?: number | null) => (x === null || x === undefined ? "–" : `$${Math.round(x).toLocaleString()}`);
export const fmtNum = (x?: number | null, d = 1) => (x === null || x === undefined ? "–" : x.toFixed(d));
