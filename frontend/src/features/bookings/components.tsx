import { Badge } from "../../shared/ui";
import type { PriceBreakdown, ReservationStatus } from "../../shared/types";
import { money } from "../properties/api";

const TONE: Record<string, "gray" | "green" | "yellow" | "red" | "blue"> = {
  PROCESSING: "blue", PENDING: "yellow", CONFIRMED: "green", COMPLETED: "gray",
  DECLINED: "red", CANCELLED: "red", REJECTED: "red", EXPIRED: "gray",
};

export function StatusBadge({ status }: { status: ReservationStatus }) {
  return <Badge tone={TONE[status] ?? "gray"}>{status}</Badge>;
}

export function PriceLines({ b }: { b: Pick<PriceBreakdown, "nights" | "nightly_price" | "subtotal" | "cleaning_fee" | "service_fee" | "total"> }) {
  return (
    <dl className="space-y-1 text-sm">
      <div className="flex justify-between"><dt className="text-slate-600">{money(b.nightly_price)} x {b.nights} night{b.nights === 1 ? "" : "s"}</dt><dd>{money(b.subtotal)}</dd></div>
      <div className="flex justify-between"><dt className="text-slate-600">Cleaning fee</dt><dd>{money(b.cleaning_fee)}</dd></div>
      <div className="flex justify-between"><dt className="text-slate-600">Service fee (10%)</dt><dd>{money(b.service_fee)}</dd></div>
      <div className="flex justify-between border-t border-slate-200 pt-1 font-semibold"><dt>Total</dt><dd>{money(b.total)}</dd></div>
    </dl>
  );
}

export const fmtDates = (ci: string, co: string) => `${ci} → ${co}`;
