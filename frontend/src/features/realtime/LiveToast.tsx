// Small pop-ups for things that happen while you are on another page (main.md Phase 4 frontend).
// Mount it once on a page: it listens on user:<me> and shows booking updates, new messages and new reviews.
import { useCallback, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";

import { useAuth } from "../../app/AuthContext";
import type { LivePush } from "../../shared/types";
import { useLiveChannel } from "../../shared/ws";

interface Toast {
  id: number;
  tone: "info" | "good" | "bad";
  text: string;
  to?: string;
}

const MAX_TOASTS = 3;
const SHOW_MS = 6000;

/** Turn one push into a toast, or null when nothing should pop up. Exported for unit tests. */
export function toastFor(push: LivePush, role: string | undefined, pathname: string): Omit<Toast, "id"> | null {
  const p = push.payload as Record<string, string | number>;
  const dates = p.check_in && p.check_out ? ` (${p.check_in} to ${p.check_out})` : "";
  switch (push.event_type) {
    case "booking.pending":
      return role === "host"
        ? { tone: "info", text: `New booking request${dates}`, to: "/host/reservations" }
        : { tone: "info", text: `Request sent${dates}. Waiting for the host.`, to: `/trips/${p.reservation_id}` };
    case "booking.approved":
      return { tone: "good", text: `Booking confirmed${dates}`, to: role === "host" ? "/host/reservations" : `/trips/${p.reservation_id}` };
    case "booking.declined":
      return { tone: "bad", text: `Booking declined${dates}`, to: role === "host" ? "/host/reservations" : `/trips/${p.reservation_id}` };
    case "booking.cancelled":
      return { tone: "bad", text: `Booking cancelled${dates}`, to: role === "host" ? "/host/reservations" : `/trips/${p.reservation_id}` };
    case "booking.expired":
      return { tone: "bad", text: `Booking request expired${dates}`, to: role === "host" ? "/host/reservations" : `/trips/${p.reservation_id}` };
    case "booking.rejected":
      return { tone: "bad", text: `Those dates were just taken${dates}. Pick other dates.`, to: `/trips/${p.reservation_id}` };
    case "message.sent":
      if (pathname === `/messages/${p.thread_id}`) return null; // you are looking at it
      return { tone: "info", text: `New message: ${String(p.preview ?? "").slice(0, 60)}`, to: `/messages/${p.thread_id}` };
    case "review.created":
      return { tone: "info", text: `New ${p.rating}-star review on your property`, to: "/host/reviews" };
    default:
      return null;
  }
}

const TONE = { info: "border-sky-300 bg-sky-50 text-sky-900", good: "border-emerald-300 bg-emerald-50 text-emerald-900", bad: "border-red-300 bg-red-50 text-red-900" };

export function LiveToast() {
  const { session } = useAuth();
  const { pathname } = useLocation();
  const [toasts, setToasts] = useState<Toast[]>([]);
  const next = useRef(1);

  const dismiss = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  useLiveChannel(session ? `user:${session.actorId}` : null, (push) => {
    const t = toastFor(push, session?.role, pathname);
    if (!t) return;
    const id = next.current++;
    setToasts((cur) => [...cur.slice(-(MAX_TOASTS - 1)), { ...t, id }]);
    window.setTimeout(() => dismiss(id), SHOW_MS);
  });

  if (toasts.length === 0) return null;
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-80 max-w-[90vw] flex-col gap-2" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} role="status" className={`pointer-events-auto flex items-start justify-between gap-2 rounded-lg border p-3 text-sm shadow-md ${TONE[t.tone]}`}>
          {t.to ? <Link to={t.to} onClick={() => dismiss(t.id)} className="hover:underline">{t.text}</Link> : <span>{t.text}</span>}
          <button aria-label="Dismiss" onClick={() => dismiss(t.id)} className="text-xs opacity-60 hover:opacity-100">✕</button>
        </div>
      ))}
    </div>
  );
}
