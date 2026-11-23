import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import { newId } from "../../../shared/api";
import { useLiveChannel } from "../../../shared/ws";
import { Button, Card, ErrorBanner, PageHeader } from "../../../shared/ui";
import { cancel, getBooking, isProcessing } from "../api";
import { MessageButton } from "../../messaging";
import { LiveBookingBadge, LiveToast } from "../../realtime";
import { PriceLines, fmtDates } from "../components";

export default function TripDetailPage() {
  const { reservationId = "" } = useParams();
  const { session } = useAuth();
  const qc = useQueryClient();
  const res = useQuery({
    queryKey: ["booking", reservationId],
    queryFn: () => getBooking(reservationId),
    refetchInterval: (q) => (q.state.data && isProcessing(q.state.data) ? 1500 : false),
  });
  useLiveChannel(session ? `user:${session.actorId}` : null, (p) => {
    if (String(p.payload.reservation_id) === reservationId) res.refetch();
  });
  const doCancel = useMutation({
    mutationFn: (reason: string) => cancel(reservationId, reason, newId()),
    onSuccess: (d) => { qc.setQueryData(["booking", reservationId], d); qc.invalidateQueries({ queryKey: ["trips"] }); },
  });

  const r = res.data && !isProcessing(res.data) ? res.data : null;
  const canReview = r && (r.status === "CONFIRMED" || r.status === "COMPLETED") && r.check_out <= new Date().toISOString().slice(0, 10);
  const canCancel = r && (r.status === "PENDING" || r.status === "CONFIRMED");

  return (
    <div className="mx-auto max-w-2xl">
      <LiveToast />
      <PageHeader title={r?.property_title ?? "Your trip"} subtitle={r ? `${r.property_city} · ${fmtDates(r.check_in, r.check_out)}` : undefined}
        actions={<Link to="/trips"><Button variant="ghost">All trips</Button></Link>} />
      <ErrorBanner error={res.error ?? doCancel.error} />
      {res.data && isProcessing(res.data) && (
        <Card><p className="flex items-center gap-2 text-sm text-sky-800">
          <span className="h-3 w-3 animate-spin rounded-full border-2 border-current border-t-transparent" /> Processing your request…
        </p></Card>
      )}
      {r && (
        <div className="space-y-4">
          <Card title="Status" actions={<LiveBookingBadge reservationId={r.reservation_id} status={r.status} />}>
            <dl className="grid grid-cols-2 gap-3 text-sm">
              <div><dt className="text-slate-500">Guests</dt><dd>{r.guest_count}</dd></div>
              <div><dt className="text-slate-500">Requested</dt><dd>{new Date(r.booking_datetime + "Z").toLocaleString()}</dd></div>
              {r.status === "PENDING" && r.hold_expires_at && (
                <div className="col-span-2"><dt className="text-slate-500">The host must answer before</dt>
                  <dd className="text-amber-700">{new Date(r.hold_expires_at + "Z").toLocaleString()}</dd></div>
              )}
              {r.cancellation_reason && <div className="col-span-2"><dt className="text-slate-500">Reason</dt><dd>{r.cancellation_reason}</dd></div>}
              {r.guest_message && <div className="col-span-2"><dt className="text-slate-500">Your message</dt><dd>{r.guest_message}</dd></div>}
            </dl>
          </Card>
          <Card title="Price"><PriceLines b={r.price_breakdown} /></Card>
          <Card title="Trace"><p className="font-mono text-xs text-slate-500">{r.trace_id}</p>
            <Link className="text-xs text-brand-600 hover:underline" to={`/traces/${r.trace_id}`}>Follow this request through the system</Link></Card>
          <div className="flex gap-2">
            <Link to={`/properties/${r.property_id}`}><Button variant="secondary">View property</Button></Link>
            <MessageButton propertyId={r.property_id} otherUserId={r.host_id} reservationId={r.reservation_id} />
            {canReview && <Link to={`/reviews/new/${r.reservation_id}`}><Button variant="secondary">Write a review</Button></Link>}
            {canCancel && (
              <Button variant="danger" loading={doCancel.isPending} onClick={() => {
                const reason = window.prompt("Why are you cancelling?", "Change of plans");
                if (reason && reason.trim()) doCancel.mutate(reason.trim());
              }}>Cancel booking</Button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
