// Typed calls for booking-service (main.md 8.4). Idempotency-Key is required on request/approve/decline/cancel:
// generate ONE key per user action and reuse it on a retry, so a double click or a network retry cannot book twice.
import { apiPost } from "../../shared/api";
import type { ISODate, Paged, Reservation, ReservationStatus } from "../../shared/types";

export type BookingRow = Reservation & {
  property_title?: string | null;
  property_city?: string | null;
  guest_name?: string | null;
};
export type Processing = { reservation_id: string; status: "PROCESSING" };
export type BookingView = BookingRow | Processing;

export const isProcessing = (r: BookingView): r is Processing => r.status === "PROCESSING";

export interface BookingRequestBody {
  property_id: string;
  check_in: ISODate;
  check_out: ISODate;
  guest_count: number;
  guest_message?: string;
}

export const requestBooking = (body: BookingRequestBody, idempotencyKey: string) =>
  apiPost<{ reservation_id: string; status: "PROCESSING"; trace_id: string }>("/bookings/request", body, { idempotencyKey });

export const getBooking = (reservation_id: string) => apiPost<BookingView>("/bookings/get", { reservation_id });

export const byGuest = (guest_id: string, when: "upcoming" | "past" | "all" = "all", status?: ReservationStatus) =>
  apiPost<Paged<BookingRow>>("/bookings/byGuest", { guest_id, when, status, page_size: 50 });

export const byProperty = (property_id: string, status?: ReservationStatus) =>
  apiPost<Paged<BookingRow>>("/bookings/byProperty", { property_id, status, page_size: 50 });

export const approve = (reservation_id: string, key: string) =>
  apiPost<BookingRow>("/bookings/approve", { reservation_id }, { idempotencyKey: key });
export const decline = (reservation_id: string, reason: string | undefined, key: string) =>
  apiPost<BookingRow>("/bookings/decline", { reservation_id, reason }, { idempotencyKey: key });
export const cancel = (reservation_id: string, reason: string, key: string) =>
  apiPost<BookingRow>("/bookings/cancel", { reservation_id, reason }, { idempotencyKey: key });

/** Rough client-side estimate shown before the request. The server computes the real price. */
export function estimate(nightly: number, cleaning: number, ci: string, co: string) {
  const nights = Math.max(0, Math.round((Date.parse(co) - Date.parse(ci)) / 86_400_000));
  const subtotal = nights * nightly;
  const serviceFee = Math.round(subtotal * 10) / 100;
  return { nights, subtotal, cleaning, serviceFee, total: subtotal + cleaning + serviceFee };
}

export const REASONS: Record<string, string> = {
  DATE_CONFLICT: "Those dates were just taken by another booking.",
  PROPERTY_UNAVAILABLE: "This property is no longer available.",
  CAPACITY_EXCEEDED: "The party is larger than the property sleeps.",
  VALIDATION_ERROR: "The dates were not valid.",
};

export const isUpcoming = (r: BookingRow, today = new Date().toISOString().slice(0, 10)) =>
  (r.status === "PENDING" || r.status === "CONFIRMED") && r.check_out >= today;
export const isCancelledKind = (r: BookingRow) => ["CANCELLED", "DECLINED", "REJECTED", "EXPIRED"].includes(r.status);
