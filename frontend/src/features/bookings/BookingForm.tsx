// Booking request box for the property page (main.md Phase 3 frontend).
// Flow: POST /bookings/request -> 202 PROCESSING -> the worker decides asynchronously -> PENDING or REJECTED.
// We learn the result two ways: a live push on user:<me> (notification-service) AND short polling of /bookings/get,
// so the page also works while the notification service is down.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "../../app/AuthContext";
import { ApiError, newId } from "../../shared/api";
import { Button, ErrorBanner } from "../../shared/ui";
import { useLiveChannel } from "../../shared/ws";
import { REASONS, estimate, getBooking, isProcessing, requestBooking } from "./api";
import { PriceLines, StatusBadge } from "./components";

export function BookingForm({ propertyId, nightly, cleaning, capacity, checkIn, checkOut, conflict, onCreated }: {
  propertyId: string; nightly: number; cleaning: number; capacity: number; checkIn: string; checkOut: string;
  conflict?: { check_in: string; check_out: string } | undefined; onCreated?: () => void;
}) {
  const { session } = useAuth();
  const [guests, setGuests] = useState(1);
  const [message, setMessage] = useState("");
  const [reservationId, setReservationId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<unknown>(null);
  // one key per distinct request: a double click or a retry re-uses it, a changed request gets a new one
  const attempt = useMemo(() => newId(), [propertyId, checkIn, checkOut, guests, message]); // eslint-disable-line react-hooks/exhaustive-deps

  const status = useQuery({
    queryKey: ["booking", reservationId],
    queryFn: () => getBooking(reservationId!),
    enabled: Boolean(reservationId),
    refetchInterval: (q) => (q.state.data && !isProcessing(q.state.data) ? false : 1500),
  });
  useLiveChannel(session ? `user:${session.actorId}` : null, (push) => {
    if (reservationId && String(push.payload.reservation_id) === reservationId) status.refetch();
  });
  useEffect(() => { setReservationId(null); setError(null); }, [checkIn, checkOut, propertyId]);

  const dates = Boolean(checkIn && checkOut && checkOut > checkIn);
  const est = dates ? estimate(nightly, cleaning, checkIn, checkOut) : null;
  const decided = status.data && !isProcessing(status.data) ? status.data : null;

  async function submit() {
    setSubmitting(true);
    setError(null);
    try {
      const res = await requestBooking({ property_id: propertyId, check_in: checkIn, check_out: checkOut,
        guest_count: guests, guest_message: message.trim() || undefined }, attempt);
      setReservationId(res.reservation_id);
      onCreated?.();
    } catch (e) {
      setError(e);
    } finally {
      setSubmitting(false);
    }
  }

  if (session?.role !== "guest") return <p className="mt-3 text-xs text-slate-500">Log in as a guest to book this stay.</p>;

  if (reservationId) {
    return (
      <div className="mt-4 space-y-3" aria-live="polite">
        {!decided && (
          <div className="flex items-center gap-2 rounded-lg bg-sky-50 p-3 text-sm text-sky-800">
            <span className="h-3 w-3 animate-spin rounded-full border-2 border-current border-t-transparent" />
            <span>Processing your request <span className="font-mono text-xs">(status PROCESSING)</span></span>
          </div>
        )}
        {decided?.status === "PENDING" && (
          <div className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
            <p><StatusBadge status="PENDING" /> Request sent. The host has until{" "}
              <b>{decided.hold_expires_at ? new Date(decided.hold_expires_at + "Z").toLocaleString() : "the hold expires"}</b> to answer.</p>
            <Link className="mt-1 inline-block text-brand-600 hover:underline" to={`/trips/${reservationId}`}>View this request</Link>
          </div>
        )}
        {decided?.status === "REJECTED" && (
          <div role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">
            <p><StatusBadge status="REJECTED" /> {decided.cancellation_reason ?? REASONS.DATE_CONFLICT}</p>
            <p className="mt-1 text-xs">Pick other dates and try again.</p>
          </div>
        )}
        {decided && decided.status !== "PENDING" && decided.status !== "REJECTED" && (
          <p className="text-sm">Status: <StatusBadge status={decided.status} /></p>
        )}
        <ErrorBanner error={status.error} />
        <Button variant="secondary" className="w-full" onClick={() => setReservationId(null)}>Make another request</Button>
      </div>
    );
  }

  return (
    <div className="mt-4 space-y-3">
      <label className="block text-sm">Guests
        <input type="number" min={1} max={capacity} value={guests} onChange={(e) => setGuests(Math.max(1, Number(e.target.value)))}
          className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm" />
        <span className="text-xs text-slate-500">Sleeps up to {capacity}</span>
      </label>
      <label className="block text-sm">Message to the host <span className="text-xs text-slate-500">(optional)</span>
        <textarea rows={2} maxLength={1000} value={message} onChange={(e) => setMessage(e.target.value)}
          className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm" />
      </label>
      {est && est.nights > 0 && (
        <div>
          <PriceLines b={{ nights: est.nights, nightly_price: nightly, subtotal: est.subtotal, cleaning_fee: est.cleaning,
            service_fee: est.serviceFee, total: est.total }} />
          <p className="mt-1 text-xs text-slate-500">Estimate. You are not charged until the host confirms.</p>
        </div>
      )}
      {error instanceof ApiError && error.code === "DATE_CONFLICT"
        ? <p role="alert" className="rounded-md bg-red-50 p-2 text-xs text-red-700">{REASONS.DATE_CONFLICT} Pick other dates.</p>
        : <ErrorBanner error={error} />}
      <Button className="w-full" loading={submitting} disabled={!dates || guests > capacity || Boolean(conflict)} onClick={submit}>
        Request to book
      </Button>
      {!dates && <p className="text-xs text-slate-500">Choose check-in and check-out dates.</p>}
      {guests > capacity && <p className="text-xs text-red-600">This stay sleeps up to {capacity} guests.</p>}
    </div>
  );
}
