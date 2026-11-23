import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ApiError } from "../../../shared/api";
import type { AvailabilityBlock } from "../../../shared/types";
import { useLiveChannel } from "../../../shared/ws";
import { Badge, Button, Card, DateRangePicker, ErrorBanner, PageHeader, Table, type Column } from "../../../shared/ui";
import { availability, getProperty } from "../api";
import { MonthCalendar } from "../components";

export default function HostAvailabilityPage() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const [range, setRange] = useState({ checkIn: "", checkOut: "" });
  const [note, setNote] = useState("");

  const prop = useQuery({ queryKey: ["property", id], queryFn: () => getProperty(id) });
  const view = useQuery({ queryKey: ["availability", id], queryFn: () => availability({ property_id: id, action: "get" }) });
  const refresh = () => qc.invalidateQueries({ queryKey: ["availability", id] });
  useLiveChannel(`property:${id}`, refresh); // a guest's booking shows up on the calendar without a reload

  const write = useMutation({
    mutationFn: (b: Omit<Parameters<typeof availability>[0], "property_id">) => availability({ property_id: id, ...b }),
    onSuccess: (data) => {
      qc.setQueryData(["availability", id], data);
      qc.invalidateQueries({ queryKey: ["property", id] });
    },
  });
  // 409 DATE_CONFLICT and 409 VERSION_CONFLICT are expected outcomes: explain them instead of a raw error
  const err = write.error instanceof ApiError ? write.error : null;
  const stale = err?.code === "VERSION_CONFLICT";

  const columns: Column<AvailabilityBlock>[] = [
    { key: "dates", header: "Dates", render: (b) => `${b.start_date} → ${b.end_date}` },
    { key: "status", header: "Status", render: (b) => <Badge tone={b.status === "BLOCKED" ? "red" : "green"}>{b.status}</Badge> },
    { key: "note", header: "Note", render: (b) => b.note ?? "" },
    { key: "v", header: "Version", render: (b) => <span className="font-mono text-xs">v{b.version}</span> },
    { key: "a", header: "", className: "text-right", render: (b) => b.status === "BLOCKED" && (
      <Button variant="secondary" loading={write.isPending && write.variables?.availability_id === b.availability_id}
        onClick={() => write.mutate({ action: "unblock", availability_id: b.availability_id, version: b.version })}>
        Unblock
      </Button>) },
  ];

  return (
    <div>
      <PageHeader title="Availability" subtitle={prop.data?.data.title}
        actions={<Link to="/host/listings"><Button variant="ghost">Back to listings</Button></Link>} />
      <ErrorBanner error={prop.error ?? view.error} />
      <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
        <div className="space-y-6">
          <Card title="Calendar">
            <MonthCalendar ranges={view.data?.taken_ranges ?? []} />
            <p className="mt-3 flex gap-3 text-xs text-slate-500">
              <span><span className="mr-1 inline-block h-2 w-2 rounded bg-red-200" />booked by a guest</span>
              <span><span className="mr-1 inline-block h-2 w-2 rounded bg-slate-300" />blocked by you</span>
            </p>
          </Card>
          <Card title="Your blocks">
            <Table rows={view.data?.blocks ?? []} columns={columns} rowKey={(b) => b.availability_id}
              empty="No upcoming blocks" />
          </Card>
        </div>
        <aside>
          <Card title="Block dates">
            <p className="mb-3 text-xs text-slate-500">The check-out day stays free. Dates held by a pending or confirmed booking cannot be blocked.</p>
            <DateRangePicker checkIn={range.checkIn} checkOut={range.checkOut} onChange={setRange} />
            <label className="mt-3 block text-sm">Private note
              <input className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm" value={note}
                onChange={(e) => setNote(e.target.value)} maxLength={255} />
            </label>
            <Button className="mt-3 w-full" disabled={!range.checkIn || !range.checkOut}
              loading={write.isPending && write.variables?.action === "block"}
              onClick={() => write.mutate({ action: "block", start_date: range.checkIn, end_date: range.checkOut, note: note || undefined })}>
              Block these dates
            </Button>
            {err?.code === "DATE_CONFLICT" && (
              <p role="alert" className="mt-3 rounded-md bg-red-50 p-2 text-xs text-red-700">
                Not blocked (DATE_CONFLICT): {err.message}
              </p>
            )}
            {stale && (
              <div role="alert" className="mt-3 rounded-md bg-amber-50 p-2 text-xs text-amber-900">
                Not changed (VERSION_CONFLICT): this block was modified elsewhere.
                <Button className="mt-2" variant="secondary" onClick={() => { write.reset(); refresh(); }}>Reload</Button>
              </div>
            )}
            {err && !stale && err.code !== "DATE_CONFLICT" && <div className="mt-3"><ErrorBanner error={err} /></div>}
          </Card>
        </aside>
      </div>
    </div>
  );
}
