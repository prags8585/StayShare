import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import { newId } from "../../../shared/api";
import { useLiveChannel } from "../../../shared/ws";
import { Button, Card, EmptyState, ErrorBanner, PageHeader } from "../../../shared/ui";
import { money } from "../../properties/api";
import { byGuest, cancel, isCancelledKind, isUpcoming, type BookingRow } from "../api";
import { LiveBookingBadge, LiveToast } from "../../realtime";
import { fmtDates } from "../components";

type Tab = "upcoming" | "past" | "cancelled";

export default function TripsPage() {
  const { session } = useAuth();
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab>("upcoming");
  const trips = useQuery({ queryKey: ["trips", session?.id], queryFn: () => byGuest(session!.id, "all") });
  // a decision, an approval or an expiry changes the list: refresh when notification-service pushes it
  useLiveChannel(session ? `user:${session.actorId}` : null, () => qc.invalidateQueries({ queryKey: ["trips"] }));
  const doCancel = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => cancel(id, reason, newId()),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["trips"] }),
  });

  const all = trips.data?.items ?? [];
  const groups: Record<Tab, BookingRow[]> = {
    upcoming: all.filter((r) => isUpcoming(r)).sort((a, b) => a.check_in.localeCompare(b.check_in)),
    cancelled: all.filter(isCancelledKind),
    past: all.filter((r) => !isUpcoming(r) && !isCancelledKind(r)),
  };
  const rows = groups[tab];

  function askCancel(r: BookingRow) {
    const reason = window.prompt(`Cancel your stay at ${r.property_title ?? "this property"}? Tell the host why:`, "Change of plans");
    if (reason && reason.trim()) doCancel.mutate({ id: r.reservation_id, reason: reason.trim() });
  }

  return (
    <div>
      <LiveToast />
      <PageHeader title="Trips" subtitle="Your booking requests and stays" />
      <div className="mb-4 flex gap-2 text-sm" role="tablist">
        {(["upcoming", "past", "cancelled"] as const).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={`rounded-full px-4 py-1.5 capitalize ${tab === t ? "bg-brand-600 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"}`}>
            {t} <span className="opacity-70">({groups[t].length})</span>
          </button>
        ))}
      </div>
      <ErrorBanner error={trips.error ?? doCancel.error} />
      {trips.data && rows.length === 0 && (
        <EmptyState title={`No ${tab} trips`} hint={tab === "upcoming" ? <Link className="text-brand-600 hover:underline" to="/search">Find a stay</Link> : undefined} />
      )}
      <div className="space-y-3">
        {rows.map((r) => (
          <Card key={r.reservation_id}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <Link to={`/trips/${r.reservation_id}`} className="font-medium hover:text-brand-600">{r.property_title ?? "Stay"}</Link>
                <p className="text-sm text-slate-500">{r.property_city} · {fmtDates(r.check_in, r.check_out)} · {r.guest_count} guest{r.guest_count === 1 ? "" : "s"}</p>
                {r.status === "PENDING" && r.hold_expires_at && (
                  <p className="mt-1 text-xs text-amber-700">Waiting for the host. Hold ends {new Date(r.hold_expires_at + "Z").toLocaleString()}</p>
                )}
                {r.cancellation_reason && isCancelledKind(r) && <p className="mt-1 text-xs text-slate-500">Reason: {r.cancellation_reason}</p>}
              </div>
              <div className="flex items-center gap-3">
                <span className="font-semibold">{money(r.total_price)}</span>
                <LiveBookingBadge reservationId={r.reservation_id} status={r.status} />
                {(r.status === "PENDING" || r.status === "CONFIRMED") && tab === "upcoming" && (
                  <Button variant="secondary" loading={doCancel.isPending && doCancel.variables?.id === r.reservation_id}
                    onClick={() => askCancel(r)}>Cancel</Button>
                )}
                {(r.status === "COMPLETED" || (r.status === "CONFIRMED" && tab === "past")) && (
                  <Link to={`/reviews/new/${r.reservation_id}`}><Button variant="secondary">Review</Button></Link>
                )}
              </div>
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}
