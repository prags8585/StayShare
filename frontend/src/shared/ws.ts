// Live updates from notification-service (main.md 8.5). PROTECTED: contract PR only.
//   useLiveChannel("property:<id>", (push) => ...)
// One shared WebSocket per tab; reconnects with backoff and resubscribes; reports notification latency.
import { useEffect, useRef } from "react";

import { apiPost, getToken } from "./api";
import type { LivePush } from "./types";

type Listener = (push: LivePush) => void;

class LiveConnection {
  private ws: WebSocket | null = null;
  private listeners = new Map<string, Set<Listener>>();
  private retry = 0;
  private timer: number | null = null;

  subscribe(channel: string, fn: Listener): () => void {
    let set = this.listeners.get(channel);
    if (!set) {
      set = new Set();
      this.listeners.set(channel, set);
      this.send({ action: "subscribe", channel });
    }
    set.add(fn);
    this.ensureOpen();
    return () => {
      set!.delete(fn);
      if (set!.size === 0) {
        this.listeners.delete(channel);
        this.send({ action: "unsubscribe", channel });
      }
    };
  }

  reset(): void {
    this.ws?.close();
    this.ws = null;
  }

  private ensureOpen(): void {
    const token = getToken();
    if (!token || (this.ws && this.ws.readyState <= WebSocket.OPEN)) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(token)}`);
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 0;
      for (const channel of this.listeners.keys()) this.send({ action: "subscribe", channel });
    };
    ws.onmessage = (msg) => {
      let push: LivePush;
      try {
        push = JSON.parse(msg.data);
      } catch {
        return;
      }
      reportLatency(push);
      this.listeners.get(push.channel)?.forEach((fn) => fn(push));
    };
    ws.onclose = () => {
      if (this.ws !== ws) return;
      this.ws = null;
      if (this.listeners.size === 0) return;
      const delay = Math.min(30_000, 500 * 2 ** this.retry++);
      if (this.timer) window.clearTimeout(this.timer);
      this.timer = window.setTimeout(() => this.ensureOpen(), delay);
    };
  }

  private send(obj: unknown): void {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(obj));
  }
}

function reportLatency(push: LivePush): void {
  const sent = Date.parse(push.event_timestamp);
  if (Number.isNaN(sent)) return;
  apiPost("/events/ingest", {
    event_type: "ui.metrics",
    entity: { entity_type: "metric", entity_id: "notification_latency_ms" },
    payload: { metric: "notification_latency_ms", value: Date.now() - sent,
      context: { channel: push.channel, event_type: push.event_type, trace_id: push.trace_id } },
  }).catch(() => undefined); // metrics are best effort
}

export const live = new LiveConnection();

/** Subscribe to a channel ("user:<actor_id>", "property:<id>", "thread:<id>") while the component is mounted. */
export function useLiveChannel(channel: string | null | undefined, onEvent: Listener): void {
  const handler = useRef(onEvent);
  handler.current = onEvent;
  useEffect(() => {
    if (!channel) return;
    return live.subscribe(channel, (p) => handler.current(p));
  }, [channel]);
}
