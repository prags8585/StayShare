// Typed calls for property-service (main.md 8.4).
// The shared apiPost() drops response headers, and the search/detail pages must show `X-Cache`
// (Mandatory feature #4), so these calls use their own axios instance with the same token + trace headers.
import axios from "axios";

import { ApiError, apiPost, getToken, newId } from "../../shared/api";
import type { ApiErrorBody, AvailabilityBlock, ISODate, Paged, Property, PropertyType } from "../../shared/types";

export type CacheState = "HIT" | "MISS" | "BYPASS" | "?";

export interface PropertySummary {
  property_id: string;
  host_id: string;
  title: string;
  city: string;
  latitude?: number | null;
  longitude?: number | null;
  neighborhood?: string | null;
  property_type: PropertyType;
  capacity: number;
  bedrooms: number;
  nightly_price: number;
  rating: number | null;
  review_count: number;
  amenities: string[];
  status: string;
  available_check_in?: ISODate | null;
  available_check_out?: ISODate | null;
  date_shift_days?: number | null;
}

export interface HostSummary {
  host_id: string;
  name: string;
  verification_status: string;
  response_rate: number;
  response_time_minutes: number;
  host_since: ISODate;
}
export type PropertyDetail = Omit<Property, "created_datetime"> & { host: HostSummary | null; created_datetime?: string };

export interface SearchBody {
  city?: string;
  check_in?: ISODate;
  check_out?: ISODate;
  flexible_days?: number;
  guests?: number;
  min_price?: number;
  max_price?: number;
  property_types?: PropertyType[];
  amenities?: string[];
  min_rating?: number;
  host_id?: string;
  text?: string;
  sort?: "relevance" | "price_asc" | "price_desc" | "rating";
  page?: number;
  page_size?: number;
  strategy?: "mysql" | "mongo";
}

export interface Timed<T> {
  data: T;
  cache: CacheState;
  ms: number;
}

const http = axios.create({ baseURL: "", timeout: 30_000 });

async function call<T>(path: string, body: unknown): Promise<Timed<T>> {
  const t0 = performance.now();
  try {
    const res = await http.post<T>(path, body, {
      headers: { Authorization: `Bearer ${getToken() ?? ""}`, "X-Trace-Id": newId() },
    });
    const cache = (res.headers["x-cache"] as CacheState | undefined) ?? "?";
    return { data: res.data, cache, ms: Math.round(performance.now() - t0) };
  } catch (err) {
    const e = err as { response?: { status: number; data?: ApiErrorBody }; message: string };
    const b = e.response?.data?.error;
    if (b) throw new ApiError(e.response!.status, b.code, b.message, b.details, b.trace_id);
    throw new ApiError(e.response?.status ?? 0, e.response ? "INTERNAL_ERROR" : "NETWORK_ERROR", e.message);
  }
}

export const searchProperties = (body: SearchBody) => call<Paged<PropertySummary>>("/properties/search", body);
export const getProperty = (property_id: string) => call<PropertyDetail>("/properties/get", { property_id });
export const savedProperties = (guest_id: string, page = 1) =>
  apiPost<Paged<PropertySummary>>("/properties/saved", { guest_id, page, page_size: 50 });
export const saveProperty = (property_id: string, saved: boolean) =>
  apiPost<{ saved: boolean }>("/properties/save", { property_id, saved });
export const deleteProperty = (property_id: string) => apiPost<{ deleted: boolean }>("/properties/delete", { property_id });

export type PropertyInput = Partial<Omit<PropertyDetail, "host" | "property_id" | "host_id" | "version" | "rating" |
  "review_count" | "created_datetime" | "updated_datetime">>;
export const createProperty = (body: PropertyInput) => apiPost<PropertyDetail>("/properties/create", body);
export const updateProperty = (property_id: string, version: number, body: PropertyInput) =>
  apiPost<PropertyDetail>("/properties/update", { property_id, version, ...body });

export interface TakenRange {
  check_in: ISODate;
  check_out: ISODate;
  source: "reservation" | "block";
}
export interface AvailabilityView {
  blocks: AvailabilityBlock[];
  taken_ranges: TakenRange[];
  block?: AvailabilityBlock | null;
}
export const availability = (body: {
  property_id: string;
  action: "get" | "block" | "unblock" | "update";
  start_date?: ISODate;
  end_date?: ISODate;
  availability_id?: string;
  version?: number;
  note?: string;
}) => apiPost<AvailabilityView>("/properties/availability", body);

/** Fire-and-forget view tracking: analytics-service turns it into a property.viewed event. */
export function reportView(property_id: string, guest_id: string | undefined, source: "search" | "detail" | "ai") {
  apiPost("/events/ingest", {
    event_type: "property.viewed",
    entity: { entity_type: "property", entity_id: property_id },
    payload: { property_id, guest_id, source },
  }).catch(() => undefined); // best effort: never block or break the page
}

export const money = (n: number) => `$${n.toFixed(2)}`;
