// Basic UI building blocks shared by every feature. PROTECTED: contract PR only.
import type { ButtonHTMLAttributes, ReactNode } from "react";

import { ApiError } from "../api";

const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

type Variant = "primary" | "secondary" | "danger" | "ghost";
const VARIANTS: Record<Variant, string> = {
  primary: "bg-brand-600 text-white hover:bg-brand-700 disabled:bg-brand-500/50",
  secondary: "bg-white text-slate-800 border border-slate-300 hover:bg-slate-50",
  danger: "bg-red-600 text-white hover:bg-red-700",
  ghost: "text-slate-700 hover:bg-slate-100",
};

export function Button({ variant = "primary", loading, className, children, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; loading?: boolean }) {
  return (
    <button {...rest} disabled={rest.disabled || loading}
      className={cx("inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium",
        "transition-colors disabled:cursor-not-allowed", VARIANTS[variant], className)}>
      {loading && <span className="h-3 w-3 animate-spin rounded-full border-2 border-current border-t-transparent" />}
      {children}
    </button>
  );
}

export function Card({ title, actions, children, className }:
  { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("rounded-xl border border-slate-200 bg-white p-5 shadow-sm", className)}>
      {(title || actions) && (
        <header className="mb-3 flex items-center justify-between gap-3">
          {title && <h2 className="text-base font-semibold">{title}</h2>}
          {actions}
        </header>
      )}
      {children}
    </section>
  );
}

const TONES = {
  gray: "bg-slate-100 text-slate-700", green: "bg-emerald-100 text-emerald-800",
  yellow: "bg-amber-100 text-amber-800", red: "bg-red-100 text-red-800", blue: "bg-sky-100 text-sky-800",
};
export function Badge({ tone = "gray", children }: { tone?: keyof typeof TONES; children: ReactNode }) {
  return <span className={cx("rounded-full px-2 py-0.5 text-xs font-medium", TONES[tone])}>{children}</span>;
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
      </div>
      {actions}
    </div>
  );
}

export interface Column<T> {
  key: string;
  header: ReactNode;
  render: (row: T) => ReactNode;
  className?: string;
}
export function Table<T>({ rows, columns, rowKey, empty = "Nothing here yet" }:
  { rows: T[]; columns: Column<T>[]; rowKey: (row: T) => string; empty?: ReactNode }) {
  if (rows.length === 0) return <EmptyState title={empty} />;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
          <tr>{columns.map((c) => <th key={c.key} className={cx("px-3 py-2", c.className)}>{c.header}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={rowKey(r)} className="border-b border-slate-100 last:border-0">
              {columns.map((c) => <td key={c.key} className={cx("px-3 py-2", c.className)}>{c.render(r)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function EmptyState({ title, hint }: { title: ReactNode; hint?: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
      <p className="font-medium text-slate-700">{title}</p>
      {hint && <p className="mt-1">{hint}</p>}
    </div>
  );
}

export function ErrorBanner({ error }: { error: unknown }) {
  if (!error) return null;
  const e = error instanceof ApiError ? error : null;
  return (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
      <p className="font-medium">{e ? `${e.code}: ${e.message}` : String(error)}</p>
      {e?.traceId && <p className="mt-1 font-mono text-xs text-red-600">trace {e.traceId}</p>}
    </div>
  );
}

/** check_out is exclusive (main.md 7.1). Values are YYYY-MM-DD strings. */
export function DateRangePicker({ checkIn, checkOut, onChange, disabled }: {
  checkIn: string; checkOut: string; onChange: (v: { checkIn: string; checkOut: string }) => void;
  disabled?: boolean;
}) {
  const today = new Date().toISOString().slice(0, 10);
  return (
    <div className="flex gap-2">
      <label className="flex flex-col text-xs text-slate-500">Check in
        <input type="date" min={today} value={checkIn} disabled={disabled}
          onChange={(e) => onChange({ checkIn: e.target.value, checkOut })}
          className="mt-1 rounded-md border border-slate-300 px-2 py-1.5 text-sm text-slate-900" />
      </label>
      <label className="flex flex-col text-xs text-slate-500">Check out
        <input type="date" min={checkIn || today} value={checkOut} disabled={disabled}
          onChange={(e) => onChange({ checkIn, checkOut: e.target.value })}
          className="mt-1 rounded-md border border-slate-300 px-2 py-1.5 text-sm text-slate-900" />
      </label>
    </div>
  );
}

/** Phase 1 placeholder: the owning teammate replaces the page that renders this. */
export function Placeholder({ title, owner, phase, todo }:
  { title: string; owner: string; phase: number; todo: string[] }) {
  return (
    <div>
      <PageHeader title={title} subtitle={`Placeholder page. Owner ${owner}, Phase ${phase} in main.md`} />
      <Card title="To build">
        <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">{todo.map((t) => <li key={t}>{t}</li>)}</ul>
      </Card>
    </div>
  );
}
