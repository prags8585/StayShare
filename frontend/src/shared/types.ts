// Shared TypeScript types mirroring main.md Sections 6-8. PROTECTED: contract PR only.

export type Role = "guest" | "host";
export type ActorId = `guest:${string}` | `host:${string}` | `service:${string}` | "system";
export type UUID = string;
export type ISODate = string; // YYYY-MM-DD
export type ISODateTime = string; // 2026-10-21T18:00:00.123Z

export interface Paged<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface ApiErrorBody {
  error: { code: ErrorCode; message: string; details: Record<string, unknown>; trace_id: string | null };
}
export type ErrorCode =
  | "VALIDATION_ERROR" | "UNAUTHENTICATED" | "FORBIDDEN" | "NOT_FOUND" | "DATE_CONFLICT"
  | "DUPLICATE_REQUEST" | "INVALID_TRANSITION" | "VERSION_CONFLICT" | "UNPROCESSABLE" | "RATE_LIMITED"
  | "INTERNAL_ERROR" | "SERVICE_UNAVAILABLE" | "TIMEOUT";

export interface LoginResponse {
  access_token: string;
  actor_id: ActorId;
  role: Role;
  expires_in: number;
}

// ---------------------------------------------------------------- entities (Section 7)
export interface Guest {
  guest_id: UUID;
  first_name: string;
  last_name: string;
  email: string;
  phone?: string | null;
  location?: string | null;
  profile_photo_url?: string | null;
  preferences?: Record<string, unknown> | null;
  saved_properties_count: number;
  booking_count: number;
  profile_created_datetime: ISODateTime;
}

export interface Host {
  host_id: UUID;
  name: string;
  email: string;
  phone?: string | null;
  profile_photo_url?: string | null;
  verification_status: "UNVERIFIED" | "PENDING" | "VERIFIED";
  response_rate: number;
  response_time_minutes: number;
  host_since: ISODate;
  access_level: "STANDARD" | "SUPERHOST" | "ADMIN";
}

export type PropertyType = "APARTMENT" | "HOUSE" | "CONDO" | "CABIN" | "VILLA" | "PRIVATE_ROOM";
export const AMENITIES = ["wifi", "kitchen", "parking", "washer", "dryer", "air_conditioning", "heating", "pool",
  "hot_tub", "gym", "pet_friendly", "workspace", "tv", "ev_charger", "self_check_in"] as const;
export type Amenity = (typeof AMENITIES)[number];

export interface Property {
  property_id: UUID;
  host_id: UUID;
  title: string;
  description?: string | null;
  property_type: PropertyType;
  address_line?: string | null;
  neighborhood?: string | null;
  city: string;
  state?: string | null;
  country: string;
  latitude?: number | null;
  longitude?: number | null;
  capacity: number;
  bedrooms: number;
  bathrooms: number;
  nightly_price: number;
  cleaning_fee: number;
  status: "ACTIVE" | "INACTIVE" | "DELETED";
  rating: number | null;
  review_count: number;
  version: number;
  amenities: Amenity[];
  created_datetime: ISODateTime;
}

export interface AvailabilityBlock {
  availability_id: UUID;
  property_id: UUID;
  start_date: ISODate;
  end_date: ISODate; // exclusive
  status: "AVAILABLE" | "BLOCKED";
  source: "HOST" | "SYSTEM" | "IMPORT";
  note?: string | null;
  version: number;
}

export type ReservationStatus =
  | "PROCESSING" | "PENDING" | "CONFIRMED" | "DECLINED" | "CANCELLED" | "REJECTED" | "EXPIRED" | "COMPLETED";

export interface PriceBreakdown {
  nights: number;
  nightly_price: number;
  subtotal: number;
  cleaning_fee: number;
  service_fee: number;
  total: number;
}

export interface Reservation {
  reservation_id: UUID;
  property_id: UUID;
  guest_id: UUID;
  host_id: UUID;
  check_in: ISODate;
  check_out: ISODate; // exclusive
  guest_count: number;
  total_price: number;
  price_breakdown: PriceBreakdown;
  booking_datetime: ISODateTime;
  status: ReservationStatus;
  hold_expires_at?: ISODateTime | null;
  cancellation_reason?: string | null;
  guest_message?: string | null;
  trace_id: UUID;
  version: number;
}

export interface Thread {
  thread_id: UUID;
  property_id: UUID;
  reservation_id?: UUID | null;
  participant_ids: ActorId[];
  last_message_at?: ISODateTime | null;
  last_message_preview?: string | null;
}

export interface Message {
  message_id: UUID;
  thread_id: UUID;
  sender_id: ActorId;
  receiver_id: ActorId;
  timestamp: ISODateTime;
  message_text: string;
  delivery_status: "SENT" | "DELIVERED" | "READ";
}

export interface Review {
  review_id: UUID;
  reservation_id: UUID;
  property_id: UUID;
  guest_id: UUID;
  host_id: UUID;
  rating: 1 | 2 | 3 | 4 | 5;
  review_text: string;
  created_datetime: ISODateTime;
  response_text?: string | null;
}

// ---------------------------------------------------------------- AI (Section 8.4)
export type AiTaskStatus =
  | "QUEUED" | "PLANNING" | "PARSING" | "ROUND_0" | "ROUND_1" | "ROUND_2" | "DECIDING" | "EXPLAINING"
  | "AWAITING_APPROVAL" | "APPROVED" | "EDITED" | "REJECTED" | "FAILED" | "TIMED_OUT";

export interface AiStreamFrame {
  type: "status" | "plan" | "opinion" | "challenge" | "response" | "vote" | "verdict" | "explanation" | "result"
    | "timeout" | "rejected_output";
  agent?: string;
  round?: number | string;
  data: Record<string, unknown>;
  ts: ISODateTime;
}

// ---------------------------------------------------------------- events (Section 6)
export interface Envelope<P = Record<string, unknown>> {
  event_id: UUID;
  event_type: string;
  schema_version: number;
  trace_id: UUID;
  timestamp: ISODateTime;
  actor_id: ActorId;
  entity: { entity_type: string; entity_id: string };
  payload: P;
  idempotency_key: string;
}

// WebSocket push from notification-service (Section 8.5)
export interface LivePush<P = Record<string, unknown>> {
  channel: string;
  event_type: string;
  trace_id: UUID;
  event_timestamp: ISODateTime;
  sent_at: ISODateTime;
  payload: P;
}
