import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import { ErrorBanner, PageHeader } from "../../../shared/ui";
import { Bars, ChartCard, Empty, fmtMoney, fmtNum, getJson, Stat } from "../charts";

interface GuestDash {
  bookings_30_days: { date: string; bookings: number }[]; bookings_30_days_total: number;
  status_summary: Record<string, number>;
  saved: { count: number; saves_last_30_days: number;
    recent: { property_id: string; title: string; city: string; nightly_price: number }[] };
  ai: { recommendations: number; avg_match_score: number | null; approvals: Record<string, number> };
}

export default function GuestDashboardPage() {
  const { session } = useAuth();
  const q = useQuery({ queryKey: ["dash-guest", session?.id], refetchInterval: 15_000,
    queryFn: () => getJson<GuestDash>("/analytics/guest/dashboard", { guest_id: session!.id }) });
  const d = q.data;
  const statuses = d ? Object.entries(d.status_summary).map(([status, n]) => ({ status, n })).sort((a, b) => b.n - a.n) : [];
  const approvals = d ? Object.entries(d.ai.approvals).map(([decision, n]) => ({ decision, n })) : [];
  const total = statuses.reduce((s, x) => s + x.n, 0);
  return (
    <div>
      <PageHeader title="Your dashboard" subtitle="Live from your reservations, saved homes and AI recommendations" />
      <ErrorBanner error={q.error} />
      {d && <>
        <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Stat label="Bookings, last 30 days" value={d.bookings_30_days_total} />
          <Stat label="Reservations, all time" value={total} />
          <Stat label="Saved homes" value={d.saved.count} hint={`${d.saved.saves_last_30_days} saved in 30 days`} />
          <Stat label="AI recommendations" value={d.ai.recommendations} />
          <Stat label="Avg match score" value={fmtNum(d.ai.avg_match_score, 2)} hint="of the homes the AI recommended" />
        </div>
        <div className="grid gap-4 lg:grid-cols-2">
          <ChartCard title="Bookings over the last 30 days" subtitle="requests you made, by day"
            table={{ columns: ["date", "bookings"], rows: d.bookings_30_days.map((x) => [x.date, x.bookings]) }}>
            <Bars data={d.bookings_30_days.map((x) => ({ ...x, day: x.date.slice(5) }))} x="day"
              series={[{ key: "bookings", name: "bookings" }]} />
          </ChartCard>
          <ChartCard title="Reservation status summary"
            table={{ columns: ["status", "count"], rows: statuses.map((x) => [x.status, x.n]) }}>
            <Bars data={statuses} x="status" series={[{ key: "n", name: "reservations" }]} layout="vertical" />
          </ChartCard>
          <ChartCard title="Recommendation approvals" subtitle="what you did with AI recommendations">
            {approvals.length ? <Bars data={approvals} x="decision" series={[{ key: "n", name: "recommendations" }]} />
              : <Empty text="No AI recommendations yet" />}
          </ChartCard>
          <ChartCard title="Saved homes" subtitle="most recent first">
            {d.saved.recent.length ? (
              <ul className="divide-y divide-slate-100 text-sm">
                {d.saved.recent.map((p) => (
                  <li key={p.property_id} className="flex justify-between py-1.5">
                    <Link to={`/properties/${p.property_id}`} className="hover:text-brand-600">{p.title}</Link>
                    <span className="tabular-nums text-slate-500">{p.city} · {fmtMoney(p.nightly_price)}</span>
                  </li>
                ))}
              </ul>
            ) : <Empty text="Nothing saved yet" />}
          </ChartCard>
        </div>
      </>}
    </div>
  );
}
