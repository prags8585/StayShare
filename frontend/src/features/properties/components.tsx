import { Link } from "react-router-dom";

import { Badge, Button } from "../../shared/ui";
import { money, type CacheState, type PropertySummary } from "./api";

/** Shows the X-Cache response header and the round-trip time, for the Redis demo (Mandatory feature #4). */
export function CacheBadge({ cache, ms }: { cache: CacheState; ms: number }) {
  const tone = cache === "HIT" ? "green" : cache === "MISS" ? "yellow" : cache === "BYPASS" ? "red" : "gray";
  return (
    <span className="inline-flex items-center gap-1 text-xs text-slate-500" title="X-Cache response header">
      <Badge tone={tone}>X-Cache: {cache}</Badge> {ms} ms
    </span>
  );
}

export function Stars({ rating, count }: { rating: number | null; count: number }) {
  if (rating === null) return <span className="text-xs text-slate-400">No reviews yet</span>;
  return <span className="text-sm">★ {rating.toFixed(2)} <span className="text-slate-400">({count})</span></span>;
}

export function PropertyCard({ p, saved, onToggleSave, saving, to }: {
  p: PropertySummary; saved?: boolean; saving?: boolean; onToggleSave?: () => void; to?: string;
}) {
  return (
    <article className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div>
        <div className="mb-1 flex items-start justify-between gap-2">
          <Link to={to ?? `/properties/${p.property_id}`} className="font-medium hover:text-brand-600">{p.title}</Link>
          {p.status !== "ACTIVE" && <Badge tone="yellow">{p.status}</Badge>}
        </div>
        <p className="text-sm text-slate-500">
          {p.neighborhood ? `${p.neighborhood}, ` : ""}{p.city} · {p.property_type.replace("_", " ").toLowerCase()}
        </p>
        <p className="mt-1 text-sm text-slate-600">
          Sleeps {p.capacity} · {p.bedrooms} bedroom{p.bedrooms === 1 ? "" : "s"}
        </p>
        {p.available_check_in && p.available_check_out && (
          <p className="mt-2 rounded-lg bg-emerald-50 px-2.5 py-2 text-xs font-medium text-emerald-800">
            {p.date_shift_days === 0 ? "Available for your exact dates" :
              `Nearest opening: ${p.available_check_in} to ${p.available_check_out} (${p.date_shift_days! > 0 ? "+" : ""}${p.date_shift_days} days)`}
          </p>
        )}
        <p className="mt-2 flex flex-wrap gap-1">
          {p.amenities.slice(0, 5).map((a) => <Badge key={a}>{a.replace("_", " ")}</Badge>)}
          {p.amenities.length > 5 && <Badge>+{p.amenities.length - 5}</Badge>}
        </p>
      </div>
      <div className="mt-3 flex items-end justify-between">
        <div>
          <p className="text-lg font-semibold">{money(p.nightly_price)}<span className="text-xs font-normal text-slate-500"> / night</span></p>
          <Stars rating={p.rating} count={p.review_count} />
        </div>
        {onToggleSave && (
          <Button variant={saved ? "primary" : "secondary"} loading={saving} onClick={onToggleSave}
            aria-pressed={saved}>
            {saved ? "♥ Saved" : "♡ Save"}
          </Button>
        )}
      </div>
    </article>
  );
}

// ---------------------------------------------------------------- availability calendar
const ymd = (d: Date) => `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;

/** Months starting at the current month. A night is taken when check_in <= day < check_out (end is exclusive). */
export function MonthCalendar({ ranges, months = 3 }: { ranges: { check_in: string; check_out: string; source: string }[]; months?: number }) {
  const now = new Date();
  const today = ymd(new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())));
  const taken = (day: string) => ranges.find((r) => r.check_in <= day && day < r.check_out);
  return (
    <div className="grid gap-4 sm:grid-cols-3">
      {Array.from({ length: months }, (_, m) => {
        const first = new Date(Date.UTC(now.getFullYear(), now.getMonth() + m, 1));
        const days = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
        return (
          <div key={m}>
            <p className="mb-1 text-center text-sm font-medium">
              {first.toLocaleString("en-US", { month: "long", year: "numeric", timeZone: "UTC" })}
            </p>
            <div className="grid grid-cols-7 gap-0.5 text-center text-xs">
              {["S", "M", "T", "W", "T", "F", "S"].map((d, i) => <span key={i} className="text-slate-400">{d}</span>)}
              {Array.from({ length: first.getUTCDay() }, (_, i) => <span key={`pad${i}`} />)}
              {Array.from({ length: days }, (_, i) => {
                const day = ymd(new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth(), i + 1)));
                const t = taken(day);
                const cls = t
                  ? t.source === "block" ? "bg-slate-300 text-slate-500 line-through" : "bg-red-100 text-red-700 line-through"
                  : day < today ? "text-slate-300" : "bg-emerald-50 text-emerald-800";
                return <span key={day} title={t ? `${t.source === "block" ? "Blocked by host" : "Booked"}` : "Available"}
                  className={`rounded py-1 ${cls}`}>{i + 1}</span>;
              })}
            </div>
          </div>
        );
      })}
    </div>
  );
}
