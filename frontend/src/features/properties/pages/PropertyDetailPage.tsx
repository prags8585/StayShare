import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import { useLiveChannel } from "../../../shared/ws";
import { Badge, Button, Card, DateRangePicker, ErrorBanner, PageHeader } from "../../../shared/ui";
import { BookingForm } from "../../bookings/BookingForm";
import { MessageButton } from "../../messaging";
import { LiveToast } from "../../realtime";
import { PropertyReviews } from "../../reviews";
import { availability, getProperty, money, reportView, saveProperty, savedProperties } from "../api";
import { CacheBadge, MonthCalendar, Stars } from "../components";

export default function PropertyDetailPage() {
  const { id = "" } = useParams();
  const { session } = useAuth();
  const qc = useQueryClient();
  const isGuest = session?.role === "guest";
  // ?check_in=&check_out= prefill the dates (used when a guest approves an AI recommendation)
  const [params] = useSearchParams();
  const [range, setRange] = useState({ checkIn: params.get("check_in") ?? "", checkOut: params.get("check_out") ?? "" });

  const prop = useQuery({ queryKey: ["property", id], queryFn: () => getProperty(id) });
  const avail = useQuery({ queryKey: ["availability", id], queryFn: () => availability({ property_id: id, action: "get" }) });
  const saved = useQuery({
    queryKey: ["saved-ids", session?.id],
    queryFn: async () => new Set((await savedProperties(session!.id)).items.map((p) => p.property_id)),
    enabled: isGuest,
  });
  const toggle = useMutation({
    mutationFn: (value: boolean) => saveProperty(id, value),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["saved-ids"] });
      qc.invalidateQueries({ queryKey: ["saved"] });
    },
  });

  // property.viewed -> analytics (best effort), once per visit
  useEffect(() => { reportView(id, isGuest ? session?.id : undefined, "detail"); }, [id, isGuest, session?.id]);

  // Live: a booking or a host block elsewhere changes the taken dates; refresh the calendar and the cached detail.
  useLiveChannel(`property:${id}`, () => {
    qc.invalidateQueries({ queryKey: ["availability", id] });
    qc.invalidateQueries({ queryKey: ["property", id] });
  });

  const p = prop.data?.data;
  const taken = avail.data?.taken_ranges ?? [];
  const conflict = range.checkIn && range.checkOut
    ? taken.find((r) => r.check_in < range.checkOut && range.checkIn < r.check_out) : undefined;
  const isSaved = saved.data?.has(id) ?? false;

  return (
    <div>
      <LiveToast />
      <ErrorBanner error={prop.error ?? toggle.error} />
      {p && (
        <>
          <PageHeader
            title={p.title}
            subtitle={`${p.neighborhood ? p.neighborhood + ", " : ""}${p.city}${p.state ? ", " + p.state : ""} · ${p.property_type.replace("_", " ").toLowerCase()}`}
            actions={
              <div className="flex items-center gap-3">
                {prop.data && <CacheBadge cache={prop.data.cache} ms={prop.data.ms} />}
                {isGuest && (
                  <Button variant={isSaved ? "primary" : "secondary"} loading={toggle.isPending} onClick={() => toggle.mutate(!isSaved)}>
                    {isSaved ? "♥ Saved" : "♡ Save"}
                  </Button>
                )}
                {session?.role === "host" && session.id === p.host_id && (
                  <Link to={`/host/listings/${p.property_id}`}><Button variant="secondary">Edit listing</Button></Link>
                )}
              </div>
            }
          />
          <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
            <div className="space-y-6">
              <Card title="About this stay">
                <p className="whitespace-pre-line text-sm text-slate-700">{p.description || "No description yet."}</p>
                <dl className="mt-4 grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
                  <div><dt className="text-slate-500">Sleeps</dt><dd>{p.capacity}</dd></div>
                  <div><dt className="text-slate-500">Bedrooms</dt><dd>{p.bedrooms}</dd></div>
                  <div><dt className="text-slate-500">Bathrooms</dt><dd>{p.bathrooms}</dd></div>
                  <div><dt className="text-slate-500">Rating</dt><dd><Stars rating={p.rating} count={p.review_count} /></dd></div>
                </dl>
              </Card>
              <Card title="Amenities">
                {p.amenities.length === 0 ? <p className="text-sm text-slate-500">None listed.</p> : (
                  <p className="flex flex-wrap gap-2">{p.amenities.map((a) => <Badge key={a} tone="blue">{a.replace("_", " ")}</Badge>)}</p>
                )}
              </Card>
              <Card title="Availability"
                actions={<span className="text-xs text-slate-500">updates live when someone books or the host blocks dates</span>}>
                <ErrorBanner error={avail.error} />
                <MonthCalendar ranges={taken} />
                <p className="mt-3 flex gap-3 text-xs text-slate-500">
                  <span><span className="mr-1 inline-block h-2 w-2 rounded bg-emerald-200" />available</span>
                  <span><span className="mr-1 inline-block h-2 w-2 rounded bg-red-200" />booked</span>
                  <span><span className="mr-1 inline-block h-2 w-2 rounded bg-slate-300" />blocked by host</span>
                </p>
              </Card>
              <PropertyReviews propertyId={id} />
            </div>

            <aside className="space-y-4">
              <Card>
                <p className="text-2xl font-semibold">{money(p.nightly_price)}<span className="text-sm font-normal text-slate-500"> / night</span></p>
                <p className="text-xs text-slate-500">+ {money(p.cleaning_fee)} cleaning fee</p>
                <div className="mt-4">
                  <DateRangePicker checkIn={range.checkIn} checkOut={range.checkOut} onChange={setRange} />
                </div>
                {conflict && (
                  <p role="alert" className="mt-3 rounded-md bg-red-50 p-2 text-xs text-red-700">
                    Those dates overlap {conflict.source === "block" ? "dates the host blocked" : "an existing booking"}
                    {" "}({conflict.check_in} to {conflict.check_out}).
                  </p>
                )}
                <BookingForm propertyId={p.property_id} nightly={p.nightly_price} cleaning={p.cleaning_fee}
                  capacity={p.capacity} checkIn={range.checkIn} checkOut={range.checkOut} conflict={conflict}
                  onCreated={() => qc.invalidateQueries({ queryKey: ["availability", id] })} />
              </Card>
              {p.host && (
                <Card title="Your host">
                  <p className="font-medium">{p.host.name}</p>
                  <p className="mt-1 flex items-center gap-2 text-xs text-slate-500">
                    <Badge tone={p.host.verification_status === "VERIFIED" ? "green" : "gray"}>{p.host.verification_status.toLowerCase()}</Badge>
                    host since {p.host.host_since}
                  </p>
                  <p className="mt-2 text-sm text-slate-600">
                    Responds to {p.host.response_rate}% of messages, usually within {p.host.response_time_minutes} min.
                  </p>
                  {isGuest && <div className="mt-3"><MessageButton propertyId={p.property_id} otherUserId={p.host_id} /></div>}
                </Card>
              )}
            </aside>
          </div>
        </>
      )}
      {prop.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
    </div>
  );
}
