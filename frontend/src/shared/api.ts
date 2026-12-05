// HTTP client for every feature (main.md 8.1). PROTECTED: contract PR only.
// Adds the JWT, a fresh X-Trace-Id per user action, and an optional Idempotency-Key.
import axios, { AxiosError } from "axios";

import type { ApiErrorBody, ErrorCode } from "./types";

const TOKEN_KEY = "stayshare.token";

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: token lives only for this page load */
  }
}

export function newId(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  // Public EC2 HTTP URLs are not secure contexts; getRandomValues is still available.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: ErrorCode | "NETWORK_ERROR",
    message: string,
    public details: Record<string, unknown> = {},
    public traceId: string | null = null,
  ) {
    super(message);
  }
}

const http = axios.create({ baseURL: "", timeout: 30_000 });

http.interceptors.request.use((config) => {
  const token = getToken();
  if (token) config.headers.Authorization = `Bearer ${token}`;
  if (!config.headers["X-Trace-Id"]) config.headers["X-Trace-Id"] = newId();
  return config;
});

function toApiError(err: unknown): ApiError {
  const e = err as AxiosError<ApiErrorBody>;
  const body = e.response?.data?.error;
  if (body) return new ApiError(e.response!.status, body.code, body.message, body.details, body.trace_id);
  if (e.response) return new ApiError(e.response.status, "INTERNAL_ERROR", e.message);
  return new ApiError(0, "NETWORK_ERROR", "Cannot reach the server");
}

export interface CallOptions {
  /** Send Idempotency-Key (required on booking/review/message writes). Reuse the same key on retry. */
  idempotencyKey?: string;
  traceId?: string;
}

function headers(opts?: CallOptions): Record<string, string> {
  const h: Record<string, string> = {};
  if (opts?.idempotencyKey) h["Idempotency-Key"] = opts.idempotencyKey;
  if (opts?.traceId) h["X-Trace-Id"] = opts.traceId;
  return h;
}

export async function apiPost<T>(path: string, body: unknown = {}, opts?: CallOptions): Promise<T> {
  try {
    return (await http.post<T>(path, body, { headers: headers(opts) })).data;
  } catch (e) {
    throw toApiError(e);
  }
}

export async function apiGet<T>(path: string, params?: Record<string, unknown>, opts?: CallOptions): Promise<T> {
  try {
    return (await http.get<T>(path, { params, headers: headers(opts) })).data;
  } catch (e) {
    throw toApiError(e);
  }
}
