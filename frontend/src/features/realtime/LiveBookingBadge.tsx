// A reservation status badge that changes by itself when the booking moves (booking.* pushes on user:<me>).
import { useEffect, useState } from "react";

import { useAuth } from "../../app/AuthContext";
import type { ReservationStatus } from "../../shared/types";
import { useLiveChannel } from "../../shared/ws";
import { StatusBadge } from "../bookings/components";

export const STATUS_OF_EVENT: Record<string, ReservationStatus> = {
  "booking.pending": "PENDING",
  "booking.approved": "CONFIRMED",
  "booking.declined": "DECLINED",
  "booking.cancelled": "CANCELLED",
  "booking.expired": "EXPIRED",
  "booking.rejected": "REJECTED",
};

export function LiveBookingBadge({ reservationId, status }: { reservationId: string; status: ReservationStatus }) {
  const { session } = useAuth();
  const [live, setLive] = useState<ReservationStatus>(status);
  const [flash, setFlash] = useState(false);
  useEffect(() => { setLive(status); }, [status]); // a refetch always wins

  useLiveChannel(session ? `user:${session.actorId}` : null, (push) => {
    const next = STATUS_OF_EVENT[push.event_type];
    if (!next || String(push.payload.reservation_id) !== reservationId) return;
    setLive(next);
    setFlash(true);
    window.setTimeout(() => setFlash(false), 1500);
  });

  return (
    <span className={`inline-flex items-center gap-1 rounded-full transition-shadow ${flash ? "ring-2 ring-brand-500" : ""}`}>
      <StatusBadge status={live} />
    </span>
  );
}
