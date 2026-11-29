import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import { ErrorBanner, PageHeader } from "../../../shared/ui";
import { Bars, ChartCard, fmtMoney, fmtNum, fmtPct, Funnel, getJson, Lines, Stat } from "../charts";

interface HostDash {
  host: { name: string }; listings: number; funnel_days: number;
  occupancy: Record<"last_30_days" | "next_30_days", { booked_nights: number; available_nights: number; rate: number }>;
  avg_nightly_price: number | null;
  revenue_trend: { month: string; revenue: number; stays: number }[];
  cancellations: { month: string; host: number; guest: number }[];
  rating_trend: { month: string; avg_rating: number; reviews: number }[];
  response: { rate: number; profile_minutes: number; measured_minutes: { n: number; p50: number | null } };
  funnel: { views: number; saves: number; requests: number; confirmed: number };
  properties: { property_id: string; title: string; nightly_price: number; rating: number | null; reviews: number;
    status: string; views_365d: number; bookings: number; revenue: number }[];
}

export default function HostDashboardPage() {
  const { session } = useAuth();
  const [days, setDays] = useState(365);
  const q = useQuery({ queryKey: ["dash-host", session?.id, days], refetchInterval: 15_000,
    queryFn: () => getJson<HostDash>("/analytics/host/dashboard", { host_id: session!.id, days }) });
  const d = q.data;
  return (
    <div>
      <PageHeader title="Host dashboard" subtitle={d ? `${d.host.name} · ${d.listings} listing(s) · live data` : undefined}
        actions={<label className="text-xs text-slate-600">Funnel window{" "}
          <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="rounded border border-slate-300 p-1">
            {[30, 90, 365].map((n) => <option key={n} value={n}>{n} days</option>)}</select></label>} />
      <ErrorBanner error={q.error} />
      {d && <>
        <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Stat label="Occupancy, last 30 days" value={fmtPct(d.occupancy.last_30_days.rate)}
            hint={`${d.occupancy.last_30_days.booked_nights} of ${d.occupancy.last_30_days.available_nights} nights`} />
          <Stat label="Occupancy, next 30 days" value={fmtPct(d.occupancy.next_30_days.rate)}
            hint={`${d.occupancy.next_30_days.booked_nights} nights booked`} />
          <Stat label="Avg nightly price" value={fmtMoney(d.avg_nightly_price)} hint="active listings" />
          <Stat label="Response rate" value={`${fmtNum(d.response.rate, 0)}%`} hint={`profile: ~${d.response.profile_minutes} min`} />
          <Stat label="Measured reply time" value={d.response.measured_minutes.p50 === null ? "–" : `${fmtNum(d.response.measured_minutes.p50, 0)} min`}
            hint={`median of ${d.response.measured_minutes.n} replies in Messages`} />
        </div>
        <div className="grid gap-4 lg:grid-cols-2">
          <ChartCard title="Views → saves → requests → confirmed" subtitle={`last ${d.funnel_days} days`}>
            <Funnel steps={[{ name: "Views", value: d.funnel.views }, { name: "Saves", value: d.funnel.saves },
              { name: "Booking requests", value: d.funnel.requests }, { name: "Confirmed", value: d.funnel.confirmed }]} />
          </ChartCard>
          <ChartCard title="Revenue by month" subtitle="confirmed and completed stays, by check-in month"
            table={{ columns: ["month", "revenue", "stays"], rows: d.revenue_trend.map((r) => [r.month, Math.round(r.revenue), r.stays]) }}>
            <Bars data={d.revenue_trend} x="month" series={[{ key: "revenue", name: "revenue ($)" }]} />
          </ChartCard>
          <ChartCard title="Cancellations by month" subtitle="who cancelled"
            table={{ columns: ["month", "host", "guest"], rows: d.cancellations.map((c) => [c.month, c.host, c.guest]) }}>
            <Bars data={d.cancellations} x="month" stacked
              series={[{ key: "host", name: "by host" }, { key: "guest", name: "by guest" }]} />
          </ChartCard>
          <ChartCard title="Rating trend" subtitle="average review rating by month"
            table={{ columns: ["month", "avg rating", "reviews"], rows: d.rating_trend.map((r) => [r.month, r.avg_rating, r.reviews]) }}>
            <Lines data={d.rating_trend} x="month" series={[{ key: "avg_rating", name: "avg rating" }]} domain={[1, 5]} />
          </ChartCard>
        </div>
        <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="mb-2 text-sm font-semibold">Listings</h3>
          <table className="w-full text-left text-sm tabular-nums">
            <thead className="text-xs text-slate-500"><tr><th>listing</th><th>price</th><th>rating</th><th>views (365 d)</th><th>bookings</th><th>revenue</th><th>status</th></tr></thead>
            <tbody>{d.properties.map((p) => (
              <tr key={p.property_id} className="border-t border-slate-100">
                <td className="py-1.5"><Link to={`/host/listings/${p.property_id}`} className="hover:text-brand-600">{p.title}</Link></td>
                <td>{fmtMoney(p.nightly_price)}</td><td>{p.rating ?? "new"} ({p.reviews})</td><td>{p.views_365d}</td>
                <td>{p.bookings}</td><td>{fmtMoney(p.revenue)}</td><td className="text-xs">{p.status}</td>
              </tr>))}</tbody>
          </table>
        </section>
      </>}
    </div>
  );
}
