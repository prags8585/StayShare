import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import { AMENITIES, type PropertyType } from "../../../shared/types";
import { LiveToast } from "../../realtime";
import {
  Button,
  Card,
  DateRangePicker,
  EmptyState,
  ErrorBanner,
  PageHeader,
} from "../../../shared/ui";
import {
  saveProperty,
  savedProperties,
  searchProperties,
  type SearchBody,
} from "../api";
import { CacheBadge, PropertyCard } from "../components";
import PropertyMap from "../components/PropertyMap";

const CITIES = [
  "San Jose",
  "San Francisco",
  "Oakland",
  "Santa Cruz",
  "Los Angeles",
  "San Diego",
];

const TYPES: PropertyType[] = [
  "APARTMENT",
  "HOUSE",
  "CONDO",
  "CABIN",
  "VILLA",
  "PRIVATE_ROOM",
];

interface Form {
  city: string;
  text: string;
  checkIn: string;
  checkOut: string;
  guests: string;
  minPrice: string;
  maxPrice: string;
  minRating: string;
  types: PropertyType[];
  amenities: string[];
  sort: NonNullable<SearchBody["sort"]>;
  strategy: NonNullable<SearchBody["strategy"]>;
  flexibleDays: number;
}

const EMPTY: Form = {
  city: "",
  text: "",
  checkIn: "",
  checkOut: "",
  guests: "",
  minPrice: "",
  maxPrice: "",
  minRating: "",
  types: [],
  amenities: [],
  sort: "relevance",
  strategy: "mysql",
  flexibleDays: 0,
};

function toBody(f: Form, page: number): SearchBody {
  const body: SearchBody = {
    sort: f.sort,
    strategy: f.strategy,
    page,
    page_size: 12,
  };

  if (f.city) body.city = f.city;
  if (f.text.trim()) body.text = f.text.trim();

  if (f.checkIn && f.checkOut) {
    body.check_in = f.checkIn;
    body.check_out = f.checkOut;

    if (f.flexibleDays) {
      body.flexible_days = f.flexibleDays;
    }
  }

  if (f.guests) body.guests = Number(f.guests);
  if (f.minPrice) body.min_price = Number(f.minPrice);
  if (f.maxPrice) body.max_price = Number(f.maxPrice);
  if (f.minRating) body.min_rating = Number(f.minRating);
  if (f.types.length) body.property_types = f.types;
  if (f.amenities.length) body.amenities = f.amenities;

  return body;
}

const toggle = <T,>(list: T[], value: T): T[] =>
  list.includes(value)
    ? list.filter((item) => item !== value)
    : [...list, value];

const input =
  "mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm";

export default function SearchPage() {
  const { session } = useAuth();
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();

  const selectedCity = searchParams.get("city") ?? "";

  const initialForm: Form = {
    ...EMPTY,
    city: selectedCity,
  };

  const [form, setForm] = useState<Form>(initialForm);
  const [applied, setApplied] = useState<Form>(initialForm);
  const [page, setPage] = useState(1);

  const isGuest = session?.role === "guest";

  const results = useQuery({
    queryKey: ["search", applied, page],
    queryFn: () => searchProperties(toBody(applied, page)),
    placeholderData: (previous) => previous,
  });

  const saved = useQuery({
    queryKey: ["saved-ids", session?.id],
    queryFn: async () =>
      new Set(
        (
          await savedProperties(session!.id)
        ).items.map((property) => property.property_id),
      ),
    enabled: isGuest,
  });

  const toggleSave = useMutation({
    mutationFn: ({ id, value }: { id: string; value: boolean }) =>
      saveProperty(id, value),

    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["saved-ids"] });
      queryClient.invalidateQueries({ queryKey: ["saved"] });
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    setApplied(form);
    setPage(1);
  }

  function resetFilters() {
    setForm(EMPTY);
    setApplied(EMPTY);
    setPage(1);
  }

  const data = results.data?.data;
  const pages = data
    ? Math.max(1, Math.ceil(data.total / data.page_size))
    : 1;

  return (
    <div>
      <LiveToast />

      <PageHeader
        title={applied.city ? `Stays in ${applied.city}` : "Search stays"}
        subtitle="Find a comfortable place for your next trip"
      />

      <div className="search-page-layout">
        <form onSubmit={submit} className="filters-form">
          <Card title="Refine your search">
            <div className="space-y-3 text-sm">
              <label className="block">
                City

                <select
                  className={input}
                  value={form.city}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      city: event.target.value,
                    })
                  }
                >
                  <option value="">Any city</option>

                  {CITIES.map((city) => (
                    <option key={city}>{city}</option>
                  ))}
                </select>
              </label>

              <label className="block">
                Keyword

                <input
                  className={input}
                  value={form.text}
                  placeholder="title or neighborhood"
                  onChange={(event) =>
                    setForm({
                      ...form,
                      text: event.target.value,
                    })
                  }
                />
              </label>

              <DateRangePicker
                checkIn={form.checkIn}
                checkOut={form.checkOut}
                onChange={(value) =>
                  setForm({
                    ...form,
                    checkIn: value.checkIn,
                    checkOut: value.checkOut,
                  })
                }
              />

              <fieldset className="filter-section">
                <legend className="mb-1 font-medium">
                  Date flexibility
                </legend>

                <div
                  className="grid grid-cols-4 gap-1 rounded-lg bg-slate-100 p-1"
                  aria-label="Date flexibility"
                >
                  {[0, 1, 2, 3].map((days) => (
                    <button
                      key={days}
                      type="button"
                      disabled={!form.checkIn || !form.checkOut}
                      onClick={() =>
                        setForm({
                          ...form,
                          flexibleDays: days,
                        })
                      }
                      className={`rounded-md px-2 py-1.5 text-xs font-medium transition ${
                        form.flexibleDays === days
                          ? "bg-white text-brand-700 shadow-sm"
                          : "text-slate-600 hover:bg-white/70 disabled:opacity-40"
                      }`}
                    >
                      {days === 0
                        ? "Exact"
                        : `±${days} day${days === 1 ? "" : "s"}`}
                    </button>
                  ))}
                </div>

                <p className="mt-1 text-xs text-slate-500">
                  We show the nearest available dates first.
                </p>
              </fieldset>

              <div className="grid grid-cols-3 gap-2">
                <label className="block">
                  Guests

                  <input
                    className={input}
                    type="number"
                    min={1}
                    max={50}
                    value={form.guests}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        guests: event.target.value,
                      })
                    }
                  />
                </label>

                <label className="block">
                  Min $

                  <input
                    className={input}
                    type="number"
                    min={0}
                    value={form.minPrice}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        minPrice: event.target.value,
                      })
                    }
                  />
                </label>

                <label className="block">
                  Max $

                  <input
                    className={input}
                    type="number"
                    min={0}
                    value={form.maxPrice}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        maxPrice: event.target.value,
                      })
                    }
                  />
                </label>
              </div>

              <label className="block">
                Minimum rating

                <select
                  className={input}
                  value={form.minRating}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      minRating: event.target.value,
                    })
                  }
                >
                  <option value="">Any</option>

                  {[3, 3.5, 4, 4.5].map((rating) => (
                    <option key={rating} value={rating}>
                      {rating}+
                    </option>
                  ))}
                </select>
              </label>

              <fieldset className="filter-section">
                <legend className="mb-1">Property type</legend>

                <div className="flex flex-wrap gap-x-3 gap-y-1">
                  {TYPES.map((type) => (
                    <label
                      key={type}
                      className="flex items-center gap-1 text-xs"
                    >
                      <input
                        type="checkbox"
                        checked={form.types.includes(type)}
                        onChange={() =>
                          setForm({
                            ...form,
                            types: toggle(form.types, type),
                          })
                        }
                      />

                      {type.replace("_", " ").toLowerCase()}
                    </label>
                  ))}
                </div>
              </fieldset>

              <fieldset className="filter-section">
                <legend className="mb-1">Must have all of</legend>

                <div className="flex flex-wrap gap-x-3 gap-y-1">
                  {AMENITIES.map((amenity) => (
                    <label
                      key={amenity}
                      className="flex items-center gap-1 text-xs"
                    >
                      <input
                        type="checkbox"
                        checked={form.amenities.includes(amenity)}
                        onChange={() =>
                          setForm({
                            ...form,
                            amenities: toggle(form.amenities, amenity),
                          })
                        }
                      />

                      {amenity.replace("_", " ")}
                    </label>
                  ))}
                </div>
              </fieldset>

              <div className="grid grid-cols-2 gap-2">
                <label className="block">
                  Sort

                  <select
                    className={input}
                    value={form.sort}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        sort: event.target.value as Form["sort"],
                      })
                    }
                  >
                    <option value="relevance">Relevance</option>
                    <option value="price_asc">
                      Price: low to high
                    </option>
                    <option value="price_desc">
                      Price: high to low
                    </option>
                    <option value="rating">Rating</option>
                  </select>
                </label>

                <label
                  className="block"
                  title="Choose the search database strategy"
                >
                  Strategy

                  <select
                    className={input}
                    value={form.strategy}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        strategy: event.target.value as Form["strategy"],
                      })
                    }
                  >
                    <option value="mysql">MySQL</option>
                    <option value="mongo">MongoDB</option>
                  </select>
                </label>
              </div>

              <div className="flex gap-2">
                <Button type="submit" className="flex-1">
                  Search
                </Button>

                <Button
                  type="button"
                  variant="ghost"
                  onClick={resetFilters}
                >
                  Reset
                </Button>
              </div>
            </div>
          </Card>
        </form>

        <section>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-sm text-slate-600">
            <span>
              {data
                ? `${data.total} stay${data.total === 1 ? "" : "s"} found`
                : "Searching…"}
            </span>

            {results.data && (
              <CacheBadge
                cache={results.data.cache}
                ms={results.data.ms}
              />
            )}
          </div>

          <ErrorBanner
            error={results.error ?? toggleSave.error}
          />

          <div className="search-results-map-layout">
            <div>
              {data && data.items.length === 0 && (
                <EmptyState
                  title="No stays match these filters"
                  hint="Try another city, higher price, or fewer amenities."
                />
              )}

              <div className="grid gap-4 sm:grid-cols-2">
                {data?.items.map((property) => (
                  <PropertyCard
                    key={property.property_id}
                    p={property}
                    saved={
                      isGuest
                        ? saved.data?.has(property.property_id)
                        : undefined
                    }
                    saving={
                      toggleSave.isPending &&
                      toggleSave.variables?.id === property.property_id
                    }
                    onToggleSave={
                      isGuest
                        ? () =>
                            toggleSave.mutate({
                              id: property.property_id,
                              value: !saved.data?.has(
                                property.property_id,
                              ),
                            })
                        : undefined
                    }
                  />
                ))}
              </div>

              {data && pages > 1 && (
                <div className="mt-5 flex items-center justify-center gap-3 text-sm">
                  <Button
                    variant="secondary"
                    disabled={page <= 1}
                    onClick={() => setPage(page - 1)}
                  >
                    Previous
                  </Button>

                  <span>
                    Page {page} of {pages}
                  </span>

                  <Button
                    variant="secondary"
                    disabled={page >= pages}
                    onClick={() => setPage(page + 1)}
                  >
                    Next
                  </Button>
                </div>
              )}
            </div>

            <PropertyMap
              city={applied.city}
              properties={data?.items ?? []}
            />
          </div>
        </section>
      </div>
    </div>
  );
}