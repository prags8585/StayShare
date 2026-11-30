import { Link } from "react-router-dom";

import { Badge } from "../../shared/ui";
import { money, type CacheState, type PropertySummary } from "./api";

export function CacheBadge({
  cache,
  ms,
}: {
  cache: CacheState;
  ms: number;
}) {
  const tone =
    cache === "HIT"
      ? "green"
      : cache === "MISS"
        ? "yellow"
        : cache === "BYPASS"
          ? "red"
          : "gray";

  return (
    <span
      className="inline-flex items-center gap-2 text-xs text-slate-500"
      title="X-Cache response header"
    >
      <Badge tone={tone}>X-Cache: {cache}</Badge>

      <span>{ms} ms</span>
    </span>
  );
}

export function Stars({
  rating,
  count,
}: {
  rating: number | null;
  count: number;
}) {
  if (rating === null) {
    return (
      <span className="text-xs font-medium text-slate-400">
        No reviews yet
      </span>
    );
  }

  return (
    <span className="stay-card-rating">
      ★ {rating.toFixed(2)}{" "}
      <span>
        ({count} {count === 1 ? "review" : "reviews"})
      </span>
    </span>
  );
}

const PROPERTY_IMAGES: Record<string, string> = {
  APARTMENT:
    "https://images.unsplash.com/photo-1522708323590-d24dbb6b0267?auto=format&fit=crop&w=900&q=85",

  HOUSE:
    "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?auto=format&fit=crop&w=900&q=85",

  CONDO:
    "https://images.unsplash.com/photo-1600607687920-4e2a09cf159d?auto=format&fit=crop&w=900&q=85",

  CABIN:
    "https://images.unsplash.com/photo-1449158743715-0a90ebb6d2d8?auto=format&fit=crop&w=900&q=85",

  VILLA:
    "https://images.unsplash.com/photo-1613490493576-7fde63acd811?auto=format&fit=crop&w=900&q=85",

  PRIVATE_ROOM:
    "https://images.unsplash.com/photo-1560185008-b033106af5c3?auto=format&fit=crop&w=900&q=85",
};

function getPropertyImage(propertyType: string) {
  return PROPERTY_IMAGES[propertyType] ?? PROPERTY_IMAGES.APARTMENT;
}

export function PropertyCard({
  p,
  saved,
  onToggleSave,
  saving,
  to,
}: {
  p: PropertySummary;
  saved?: boolean;
  saving?: boolean;
  onToggleSave?: () => void;
  to?: string;
}) {
  const image = getPropertyImage(p.property_type);

  return (
    <article className="stay-card">
      <div
        className="stay-card-image"
        style={{
          backgroundImage: `url("${image}")`,
        }}
      >
        <span className="stay-card-image-label">
          {p.property_type.replace("_", " ").toLowerCase()}
        </span>

        {onToggleSave && (
          <button
            type="button"
            className="stay-card-heart"
            onClick={onToggleSave}
            disabled={saving}
            aria-label={
              saved ? "Remove from saved properties" : "Save property"
            }
            aria-pressed={saved}
          >
            {saved ? "♥" : "♡"}
          </button>
        )}
      </div>

      <div className="stay-card-body">
        <div className="mb-3">
          <Link
            to={to ?? `/properties/${p.property_id}`}
            className="stay-card-title"
          >
            {p.title}
          </Link>

          <p className="stay-card-meta">
            {p.neighborhood ? `${p.neighborhood}, ` : ""}
            {p.city}
          </p>

          <p className="stay-card-meta">
            Sleeps {p.capacity} · {p.bedrooms} bedroom
            {p.bedrooms === 1 ? "" : "s"}
          </p>
        </div>

        {p.available_check_in && p.available_check_out && (
          <p className="mb-3 rounded-xl bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">
            {p.date_shift_days === 0
              ? "Available for your exact dates"
              : `Nearest opening: ${p.available_check_in} to ${p.available_check_out}`}
          </p>
        )}

        <div className="mb-4 flex flex-wrap gap-1">
          {p.amenities.slice(0, 4).map((amenity) => (
            <span
              key={amenity}
              className="rounded-full bg-[#f7f3ee] px-2.5 py-1 text-[11px] font-semibold text-slate-600"
            >
              {amenity.replace("_", " ")}
            </span>
          ))}

          {p.amenities.length > 4 && (
            <span className="rounded-full bg-[#f7f3ee] px-2.5 py-1 text-[11px] font-semibold text-slate-500">
              +{p.amenities.length - 4}
            </span>
          )}
        </div>

        <div className="flex items-end justify-between gap-3">
          <div>
            <p className="stay-card-price">
              {money(p.nightly_price)}
              <span> / night</span>
            </p>

            <div className="mt-1">
              <Stars
                rating={p.rating}
                count={p.review_count}
              />
            </div>
          </div>

          <Link
            to={to ?? `/properties/${p.property_id}`}
            className="rounded-xl bg-[#fff0f2] px-3 py-2 text-xs font-bold text-[#c5304d] transition hover:bg-[#ffe0e5]"
          >
            View stay
          </Link>
        </div>
      </div>
    </article>
  );
}

// -----------------------------------------------------------------------------
// Availability calendar
// -----------------------------------------------------------------------------

const ymd = (date: Date) =>
  `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(
    2,
    "0",
  )}-${String(date.getUTCDate()).padStart(2, "0")}`;

/**
 * Months starting at the current month.
 * A night is taken when check_in <= day < check_out.
 */
export function MonthCalendar({
  ranges,
  months = 3,
}: {
  ranges: {
    check_in: string;
    check_out: string;
    source: string;
  }[];
  months?: number;
}) {
  const now = new Date();

  const today = ymd(
    new Date(
      Date.UTC(
        now.getFullYear(),
        now.getMonth(),
        now.getDate(),
      ),
    ),
  );

  const taken = (day: string) =>
    ranges.find(
      (range) =>
        range.check_in <= day &&
        day < range.check_out,
    );

  return (
    <div className="grid gap-5 sm:grid-cols-3">
      {Array.from({ length: months }, (_, monthIndex) => {
        const first = new Date(
          Date.UTC(
            now.getFullYear(),
            now.getMonth() + monthIndex,
            1,
          ),
        );

        const daysInMonth = new Date(
          Date.UTC(
            first.getUTCFullYear(),
            first.getUTCMonth() + 1,
            0,
          ),
        ).getUTCDate();

        return (
          <div
            key={monthIndex}
            className="rounded-2xl border border-[#eee9e2] bg-[#fffdfb] p-4"
          >
            <p className="mb-4 text-center text-sm font-bold text-slate-900">
              {first.toLocaleString("en-US", {
                month: "long",
                year: "numeric",
                timeZone: "UTC",
              })}
            </p>

            <div className="grid grid-cols-7 gap-1 text-center text-xs">
              {["S", "M", "T", "W", "T", "F", "S"].map(
                (dayName, index) => (
                  <span
                    key={`${dayName}-${index}`}
                    className="pb-1 font-semibold text-slate-400"
                  >
                    {dayName}
                  </span>
                ),
              )}

              {Array.from(
                { length: first.getUTCDay() },
                (_, index) => (
                  <span key={`padding-${index}`} />
                ),
              )}

              {Array.from(
                { length: daysInMonth },
                (_, index) => {
                  const day = ymd(
                    new Date(
                      Date.UTC(
                        first.getUTCFullYear(),
                        first.getUTCMonth(),
                        index + 1,
                      ),
                    ),
                  );

                  const reserved = taken(day);

                  let className =
                    "rounded-lg py-1.5 font-medium transition";

                  if (reserved) {
                    className +=
                      reserved.source === "block"
                        ? " bg-slate-200 text-slate-500 line-through"
                        : " bg-red-100 text-red-700 line-through";
                  } else if (day < today) {
                    className += " text-slate-300";
                  } else {
                    className +=
                      " bg-emerald-50 text-emerald-800 hover:bg-emerald-100";
                  }

                  return (
                    <span
                      key={day}
                      title={
                        reserved
                          ? reserved.source === "block"
                            ? "Blocked by host"
                            : "Booked"
                          : "Available"
                      }
                      className={className}
                    >
                      {index + 1}
                    </span>
                  );
                },
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}