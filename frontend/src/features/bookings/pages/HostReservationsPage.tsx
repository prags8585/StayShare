import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import { newId } from "../../../shared/api";
import type { ReservationStatus } from "../../../shared/types";
import { useLiveChannel } from "../../../shared/ws";
import { Button, ErrorBanner, PageHeader, Table, type Column } from "../../../shared/ui";
import { money, searchProperties } from "../../properties/api";
import { approve, byProperty, cancel, decline, type BookingRow } from "../api";
import { MessageButton } from "../../messaging";
import { LiveBookingBadge, LiveToast } from "../../realtime";
import { fmtDates } from "../components";

const FILTERS: (ReservationStatus | "ALL")[] = ["PENDING", "CONFIRMED", "ALL", "DECLINED", "CANCELLED", "REJECTED", "EXPIRED"];

export default function HostReservationsPage() {
  const { session } = useAuth();
  const qc = useQueryClient();
  const [filter, setFilter] = useState<ReservationStatus | "ALL">("PENDING");

  const props = useQuery({
    queryKey: ["my-listings", session?.id],
    queryFn: () => searchProperties({ host_id: session!.id, page_size: 50 }),
  });
  const ids = props.data?.data.items.map((p) => p.property_id) ?? [];
  const lists = useQueries({
    queries: ids.map((id) => ({
      queryKey: ["host-reservations", id, filter],
      queryFn: () => byProperty(id, filter === "ALL" ? undefined : filter),
    })),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["host-reservations"] });
  // a new booking.pending or a guest cancelling arrives on user:<host>
  useLiveChannel(session ? `user:${session.actorId}` : null, refresh);

  const act = useMutation({
    mutationFn: async ({ r, kind }: { r: BookingRow; kind: "approve" | "decline" | "cancel" }) => {
      const key = newId(); // one key per click
      if (kind === "approve") return approve(r.reservation_id, key);
      if (kind === "decline") {
        const reason = window.prompt("Reason for declining (optional, shown to the guest):") ?? undefined;
        return decline(r.reservation_id, reason?.trim() || undefined, key);
      }
      const reason = window.prompt("Reason for cancelling (shown to the guest):", "Property unavailable");
      if (!reason?.trim()) throw new Error("Cancellation needs a reason");
      return cancel(r.reservation_id, reason.trim(), key);
    },
    onSuccess: refresh,
  });

  const rows = lists.flatMap((l) => l.data?.items ?? []).sort((a, b) => a.check_in.localeCompare(b.check_in));
  const busy = (r: BookingRow, k: string) => act.isPending && act.variables?.r.reservation_id === r.reservation_id && act.variables.kind === k;

  const columns: Column<BookingRow>[] = [
    { key: "guest", header: "Guest", render: (r) => <div><p className="font-medium">{r.guest_name ?? r.guest_id.slice(0, 8)}</p>
      {r.guest_message && <p className="max-w-xs truncate text-xs text-slate-500" title={r.guest_message}>“{r.guest_message}”</p>}</div> },
    { key: "property", header: "Property", render: (r) => <Link className="hover:text-brand-600" to={`/properties/${r.property_id}`}>{r.property_title}</Link> },
    { key: "dates", header: "Dates", render: (r) => <span className="whitespace-nowrap">{fmtDates(r.check_in, r.check_out)}</span> },
    { key: "guests", header: "Guests", render: (r) => r.guest_count },
    { key: "total", header: "Total", render: (r) => money(r.total_price) },
    { key: "status", header: "Status", render: (r) => <div><LiveBookingBadge reservationId={r.reservation_id} status={r.status} />
      {r.status === "PENDING" && r.hold_expires_at && <p className="mt-1 text-xs text-amber-700">answer by {new Date(r.hold_expires_at + "Z").toLocaleString()}</p>}</div> },
    { key: "actions", header: "", className: "text-right", render: (r) => (
      <div className="flex justify-end gap-2">
        <MessageButton propertyId={r.property_id} otherUserId={r.guest_id} reservationId={r.reservation_id} label="Message" />
        {r.status === "PENDING" && <>
          <Button loading={busy(r, "approve")} onClick={() => act.mutate({ r, kind: "approve" })}>Approve</Button>
          <Button variant="secondary" loading={busy(r, "decline")} onClick={() => act.mutate({ r, kind: "decline" })}>Decline</Button>
        </>}
        {(r.status === "PENDING" || r.status === "CONFIRMED") &&
          <Button variant="danger" loading={busy(r, "cancel")} onClick={() => act.mutate({ r, kind: "cancel" })}>Cancel</Button>}
      </div>) },
  ];

  return (
    <div>
      <LiveToast />
      <PageHeader title="Reservations" subtitle="Requests for your properties" />
      <div className="mb-4 flex flex-wrap gap-2 text-sm">
        {FILTERS.map((f) => (
          <button key={f} onClick={() => setFilter(f)}
            className={`rounded-full px-3 py-1 ${filter === f ? "bg-brand-600 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"}`}>
            {f === "ALL" ? "All" : f.charAt(0) + f.slice(1).toLowerCase()}
          </button>
        ))}
      </div>
      <ErrorBanner error={props.error ?? lists.find((l) => l.error)?.error ?? act.error} />
      {props.data && ids.length === 0 && <p className="text-sm text-slate-500">You have no properties yet. <Link className="text-brand-600 hover:underline" to="/host/listings/new">Create a listing</Link>.</p>}
      {ids.length > 0 && <Table rows={rows} columns={columns} rowKey={(r) => r.reservation_id}
        empty={lists.some((l) => l.isLoading) ? "Loading…" : `No ${filter === "ALL" ? "" : filter.toLowerCase() + " "}reservations`} />}
    </div>
  );
}
