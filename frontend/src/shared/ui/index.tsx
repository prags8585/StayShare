// Shared UI building blocks for StayShare.

import type { ButtonHTMLAttributes, ReactNode } from "react";

import { ApiError } from "../api";

const cx = (...classes: (string | false | null | undefined)[]) =>
  classes.filter(Boolean).join(" ");

type Variant = "primary" | "secondary" | "danger" | "ghost";

export function Button({
  variant = "primary",
  loading,
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  loading?: boolean;
}) {
  return (
    <button
      {...rest}
      disabled={rest.disabled || loading}
      className={cx(
        "app-button inline-flex items-center justify-center gap-2",
        `app-button-${variant}`,
        "transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
    >
      {loading && (
        <span className="h-3 w-3 animate-spin rounded-full border-2 border-current border-t-transparent" />
      )}

      {children}
    </button>
  );
}

export function Card({
  title,
  actions,
  children,
  className,
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cx("surface-card p-5", className)}>
      {(title || actions) && (
        <header className="mb-4 flex items-center justify-between gap-3">
          {title && (
            <h2 className="text-base font-bold tracking-tight text-slate-900">
              {title}
            </h2>
          )}

          {actions}
        </header>
      )}

      {children}
    </section>
  );
}

const TONES = {
  gray: "bg-slate-100 text-slate-700",
  green: "bg-emerald-100 text-emerald-800",
  yellow: "bg-amber-100 text-amber-800",
  red: "bg-red-100 text-red-800",
  blue: "bg-sky-100 text-sky-800",
};

export function Badge({
  tone = "gray",
  children,
}: {
  tone?: keyof typeof TONES;
  children: ReactNode;
}) {
  return (
    <span
      className={cx(
        "rounded-full px-2.5 py-1 text-xs font-semibold",
        TONES[tone],
      )}
    >
      {children}
    </span>
  );
}

export function PageHeader({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: string;
  actions?: ReactNode;
}) {
  return (
    <div className="page-heading flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1>{title}</h1>

        {subtitle && <p>{subtitle}</p>}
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

export function Table<T>({
  rows,
  columns,
  rowKey,
  empty = "Nothing here yet",
}: {
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T) => string;
  empty?: ReactNode;
}) {
  if (rows.length === 0) {
    return <EmptyState title={empty} />;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-[#e9e5df] text-xs uppercase tracking-wide text-slate-500">
          <tr>
            {columns.map((column) => (
              <th
                key={column.key}
                className={cx("px-3 py-3", column.className)}
              >
                {column.header}
              </th>
            ))}
          </tr>
        </thead>

        <tbody>
          {rows.map((row) => (
            <tr
              key={rowKey(row)}
              className="border-b border-[#f0ece7] last:border-0 hover:bg-[#fffaf7]"
            >
              {columns.map((column) => (
                <td
                  key={column.key}
                  className={cx("px-3 py-3", column.className)}
                >
                  {column.render(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function EmptyState({
  title,
  hint,
}: {
  title: ReactNode;
  hint?: ReactNode;
}) {
  return (
    <div className="rounded-2xl border border-dashed border-[#ddd8d1] bg-white/70 p-10 text-center text-sm text-slate-500">
      <div className="mx-auto mb-3 grid h-12 w-12 place-items-center rounded-full bg-[#fff0f2] text-xl text-[#d83b57]">
        ✦
      </div>

      <p className="font-bold text-slate-800">{title}</p>

      {hint && <p className="mt-2">{hint}</p>}
    </div>
  );
}

export function ErrorBanner({ error }: { error: unknown }) {
  if (!error) {
    return null;
  }

  const apiError = error instanceof ApiError ? error : null;

  return (
    <div
      role="alert"
      className="rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-800"
    >
      <p className="font-semibold">
        {apiError ? `${apiError.code}: ${apiError.message}` : String(error)}
      </p>

      {apiError?.traceId && (
        <p className="mt-2 font-mono text-xs text-red-600">
          trace {apiError.traceId}
        </p>
      )}
    </div>
  );
}

/**
 * check_out is exclusive.
 * Values use YYYY-MM-DD format.
 */
export function DateRangePicker({
  checkIn,
  checkOut,
  onChange,
  disabled,
}: {
  checkIn: string;
  checkOut: string;
  onChange: (value: {
    checkIn: string;
    checkOut: string;
  }) => void;
  disabled?: boolean;
}) {
  const today = new Date().toISOString().slice(0, 10);

  return (
    <div className="grid grid-cols-2 gap-3">
      <label className="flex flex-col text-xs font-semibold text-slate-500">
        Check in

        <input
          type="date"
          min={today}
          value={checkIn}
          disabled={disabled}
          onChange={(event) =>
            onChange({
              checkIn: event.target.value,
              checkOut,
            })
          }
          className="mt-2 rounded-xl border border-slate-300 px-3 py-2 text-sm text-slate-900"
        />
      </label>

      <label className="flex flex-col text-xs font-semibold text-slate-500">
        Check out

        <input
          type="date"
          min={checkIn || today}
          value={checkOut}
          disabled={disabled}
          onChange={(event) =>
            onChange({
              checkIn,
              checkOut: event.target.value,
            })
          }
          className="mt-2 rounded-xl border border-slate-300 px-3 py-2 text-sm text-slate-900"
        />
      </label>
    </div>
  );
}

export function Placeholder({
  title,
  owner,
  phase,
  todo,
}: {
  title: string;
  owner: string;
  phase: number;
  todo: string[];
}) {
  return (
    <div>
      <PageHeader
        title={title}
        subtitle={`Placeholder page. Owner ${owner}, Phase ${phase} in main.md`}
      />

      <Card title="To build">
        <ul className="list-disc space-y-2 pl-5 text-sm text-slate-700">
          {todo.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </Card>
    </div>
  );
}