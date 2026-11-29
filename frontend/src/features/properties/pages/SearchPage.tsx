import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { useAuth } from "../../../app/AuthContext";
import { AMENITIES, type PropertyType } from "../../../shared/types";
import { LiveToast } from "../../realtime";
import { Button, Card, DateRangePicker, EmptyState, ErrorBanner, PageHeader } from "../../../shared/ui";
import { saveProperty, savedProperties, searchProperties, type SearchBody } from "../api";
import { CacheBadge, PropertyCard } from "../components";

const CITIES = ["San Jose", "San Francisco", "Oakland", "Santa Cruz", "Los Angeles", "San Diego"];
const TYPES: PropertyType[] = ["APARTMENT", "HOUSE", "CONDO", "CABIN", "VILLA", "PRIVATE_ROOM"];

interface Form {
  city: string; text: string; checkIn: string; checkOut: string; guests: string; minPrice: string; maxPrice: string;
  minRating: string; types: PropertyType[]; amenities: string[]; sort: NonNullable<SearchBody["sort"]>;
  strategy: NonNullable<SearchBody["strategy"]>; flexibleDays: number;
}
const EMPTY: Form = {
  city: "", text: "", checkIn: "", checkOut: "", guests: "", minPrice: "", maxPrice: "", minRating: "",
  types: [], amenities: [], sort: "relevance", strategy: "mysql", flexibleDays: 0,
};

function toBody(f: Form, page: number): SearchBody {
  const b: SearchBody = { sort: f.sort, strategy: f.strategy, page, page_size: 12 };
  if (f.city) b.city = f.city;
  if (f.text.trim()) b.text = f.text.trim();
  if (f.checkIn && f.checkOut) {
    b.check_in = f.checkIn;
    b.check_out = f.checkOut;
    if (f.flexibleDays) b.flexible_days = f.flexibleDays;
  }
  if (f.guests) b.guests = Number(f.guests);
  if (f.minPrice) b.min_price = Number(f.minPrice);
  if (f.maxPrice) b.max_price = Number(f.maxPrice);
  if (f.minRating) b.min_rating = Number(f.minRating);
  if (f.types.length) b.property_types = f.types;
  if (f.amenities.length) b.amenities = f.amenities;
  return b;
}

const toggle = <T,>(list: T[], v: T): T[] => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
const input = "mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm";

export default function SearchPage() {
  const { session } = useAuth();
  const qc = useQueryClient();
  const [form, setForm] = useState<Form>(EMPTY);
  const [applied, setApplied] = useState<Form>(EMPTY);
  const [page, setPage] = useState(1);
  const isGuest = session?.role === "guest";

  const results = useQuery({
    queryKey: ["search", applied, page],
    queryFn: () => searchProperties(toBody(applied, page)),
    placeholderData: (prev) => prev,
  });
  const saved = useQuery({
    queryKey: ["saved-ids", session?.id],
    queryFn: async () => new Set((await savedProperties(session!.id)).items.map((p) => p.property_id)),
    enabled: isGuest,
  });
  const toggleSave = useMutation({
    mutationFn: ({ id, value }: { id: string; value: boolean }) => saveProperty(id, value),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["saved-ids"] });
      qc.invalidateQueries({ queryKey: ["saved"] });
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    setApplied(form);
    setPage(1);
  }

  const data = results.data?.data;
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <div>
      <LiveToast />
      <PageHeader title="Search stays" subtitle="Filter by city, dates, price, type, amenities and rating" />
      <div className="grid gap-6 lg:grid-cols-[18rem_1fr]">
        <form onSubmit={submit} className="space-y-3">
          <Card title="Filters">
            <div className="space-y-3 text-sm">
              <label className="block">City
                <select className={input} value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })}>
                  <option value="">Any city</option>
                  {CITIES.map((c) => <option key={c}>{c}</option>)}
                </select>
              </label>
              <label className="block">Keyword
                <input className={input} value={form.text} placeholder="title or neighborhood"
                  onChange={(e) => setForm({ ...form, text: e.target.value })} />
              </label>
              <DateRangePicker checkIn={form.checkIn} checkOut={form.checkOut}
                onChange={(v) => setForm({ ...form, checkIn: v.checkIn, checkOut: v.checkOut })} />
              <fieldset>
                <legend className="mb-1 font-medium">Date flexibility</legend>
                <div className="grid grid-cols-4 gap-1 rounded-lg bg-slate-100 p-1" aria-label="Date flexibility">
                  {[0, 1, 2, 3].map((days) => (
                    <button key={days} type="button" disabled={!form.checkIn || !form.checkOut}
                      onClick={() => setForm({ ...form, flexibleDays: days })}
                      className={`rounded-md px-2 py-1.5 text-xs font-medium transition ${form.flexibleDays === days
                        ? "bg-white text-brand-700 shadow-sm" : "text-slate-600 hover:bg-white/70 disabled:opacity-40"}`}>
                      {days === 0 ? "Exact" : `±${days} day${days === 1 ? "" : "s"}`}
                    </button>
                  ))}
                </div>
                <p className="mt-1 text-xs text-slate-500">We show the nearest available dates first.</p>
              </fieldset>
              <div className="grid grid-cols-3 gap-2">
                <label className="block">Guests
                  <input className={input} type="number" min={1} max={50} value={form.guests}
                    onChange={(e) => setForm({ ...form, guests: e.target.value })} />
                </label>
                <label className="block">Min $
                  <input className={input} type="number" min={0} value={form.minPrice}
                    onChange={(e) => setForm({ ...form, minPrice: e.target.value })} />
                </label>
                <label className="block">Max $
                  <input className={input} type="number" min={0} value={form.maxPrice}
                    onChange={(e) => setForm({ ...form, maxPrice: e.target.value })} />
                </label>
              </div>
              <label className="block">Minimum rating
                <select className={input} value={form.minRating} onChange={(e) => setForm({ ...form, minRating: e.target.value })}>
                  <option value="">Any</option>
                  {[3, 3.5, 4, 4.5].map((r) => <option key={r} value={r}>{r}+</option>)}
                </select>
              </label>
              <fieldset>
                <legend className="mb-1">Property type</legend>
                <div className="flex flex-wrap gap-x-3 gap-y-1">
                  {TYPES.map((t) => (
                    <label key={t} className="flex items-center gap-1 text-xs">
                      <input type="checkbox" checked={form.types.includes(t)}
                        onChange={() => setForm({ ...form, types: toggle(form.types, t) })} />
                      {t.replace("_", " ").toLowerCase()}
                    </label>
                  ))}
                </div>
              </fieldset>
              <fieldset>
                <legend className="mb-1">Must have all of</legend>
                <div className="flex flex-wrap gap-x-3 gap-y-1">
                  {AMENITIES.map((a) => (
                    <label key={a} className="flex items-center gap-1 text-xs">
                      <input type="checkbox" checked={form.amenities.includes(a)}
                        onChange={() => setForm({ ...form, amenities: toggle(form.amenities, a) })} />
                      {a.replace("_", " ")}
                    </label>
                  ))}
                </div>
              </fieldset>
              <div className="grid grid-cols-2 gap-2">
                <label className="block">Sort
                  <select className={input} value={form.sort}
                    onChange={(e) => setForm({ ...form, sort: e.target.value as Form["sort"] })}>
                    <option value="relevance">Relevance</option>
                    <option value="price_asc">Price: low to high</option>
                    <option value="price_desc">Price: high to low</option>
                    <option value="rating">Rating</option>
                  </select>
                </label>
                <label className="block" title="mysql: indexed SQL. mongo: denormalised property_search collection">
                  Strategy
                  <select className={input} value={form.strategy}
                    onChange={(e) => setForm({ ...form, strategy: e.target.value as Form["strategy"] })}>
                    <option value="mysql">MySQL</option>
                    <option value="mongo">MongoDB</option>
                  </select>
                </label>
              </div>
              <div className="flex gap-2">
                <Button type="submit" className="flex-1">Search</Button>
                <Button type="button" variant="ghost" onClick={() => { setForm(EMPTY); setApplied(EMPTY); setPage(1); }}>
                  Reset
                </Button>
              </div>
            </div>
          </Card>
        </form>

        <section>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-sm text-slate-600">
            <span>{data ? `${data.total} stay${data.total === 1 ? "" : "s"} found` : "Searching…"}</span>
            {results.data && <CacheBadge cache={results.data.cache} ms={results.data.ms} />}
          </div>
          <ErrorBanner error={results.error ?? toggleSave.error} />
          {data && data.items.length === 0 && (
            <EmptyState title="No stays match these filters" hint="Try other dates, a higher price or fewer amenities." />
          )}
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {data?.items.map((p) => (
              <PropertyCard key={p.property_id} p={p}
                saved={isGuest ? saved.data?.has(p.property_id) : undefined}
                saving={toggleSave.isPending && toggleSave.variables?.id === p.property_id}
                onToggleSave={isGuest ? () => toggleSave.mutate({ id: p.property_id, value: !saved.data?.has(p.property_id) }) : undefined} />
            ))}
          </div>
          {data && pages > 1 && (
            <div className="mt-4 flex items-center justify-center gap-3 text-sm">
              <Button variant="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
              <span>Page {page} of {pages}</span>
              <Button variant="secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
