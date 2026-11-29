// One conversation. New messages arrive on thread:<id> (notification-service) without a refresh; a slow
// 15 s poll is the fallback while the live channel is down.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import { ApiError, newId } from "../../../shared/api";
import { Button, Card, ErrorBanner, PageHeader } from "../../../shared/ui";
import { useLiveChannel } from "../../../shared/ws";
import { LiveToast } from "../../realtime";
import { getThread, listMessages, markRead, sendMessage } from "../api";

export default function ThreadPage() {
  const { threadId = "" } = useParams();
  const { session } = useAuth();
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  // one key per distinct message: a double click or an automatic retry re-uses it, so it is stored once
  const key = useMemo(() => newId(), [text]); // eslint-disable-line react-hooks/exhaustive-deps

  const thread = useQuery({ queryKey: ["thread", threadId], queryFn: () => getThread(threadId) });
  const messages = useQuery({
    queryKey: ["messages", threadId],
    queryFn: () => listMessages(threadId),
    refetchInterval: 15_000,
  });
  useLiveChannel(`thread:${threadId}`, () => {
    qc.invalidateQueries({ queryKey: ["messages", threadId] });
    qc.invalidateQueries({ queryKey: ["threads"] });
  });

  const items = messages.data?.items ?? [];
  const last = items[items.length - 1];
  // mark what the other person wrote as read once it is on screen
  useEffect(() => {
    if (!session || !last || last.sender_id === session.id) return;
    markRead(threadId, last.message_id).then(() => qc.invalidateQueries({ queryKey: ["threads"] })).catch(() => undefined);
  }, [last?.message_id, session?.id, threadId]); // eslint-disable-line react-hooks/exhaustive-deps
  // Block body on purpose: newer Chrome returns a Promise from scrollIntoView, and an effect may only return a cleanup
  // function, so an expression body made React call the Promise on unmount ("destroy is not a function").
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [last?.message_id]);

  const send = useMutation({
    mutationFn: async (body: string) => {
      try {
        return await sendMessage(threadId, body, key);
      } catch (e) {
        // 503 = stored but not announced yet, or the network blipped: the same key makes the retry safe
        if (e instanceof ApiError && (e.status === 503 || e.status === 0)) return sendMessage(threadId, body, key);
        throw e;
      }
    },
    onSuccess: () => {
      setText("");
      qc.invalidateQueries({ queryKey: ["messages", threadId] });
      qc.invalidateQueries({ queryKey: ["threads"] });
    },
  });

  const t = thread.data;
  return (
    <div className="mx-auto max-w-2xl">
      <LiveToast />
      <PageHeader title={t?.other?.name ?? "Conversation"} subtitle={t?.property_title ?? undefined}
        actions={<Link to="/messages"><Button variant="ghost">All messages</Button></Link>} />
      <ErrorBanner error={thread.error ?? messages.error} />
      <Card className="flex h-[60vh] flex-col">
        <div className="flex-1 space-y-2 overflow-y-auto pr-1" aria-live="polite">
          {messages.data?.has_more && <p className="text-center text-xs text-slate-400">Older messages are not shown</p>}
          {items.length === 0 && !messages.isLoading && <p className="text-center text-sm text-slate-500">Say hello 👋</p>}
          {items.map((m) => {
            const mine = m.sender_id === session?.id;
            return (
              <div key={m.message_id} className={`flex ${mine ? "justify-end" : "justify-start"}`}>
                <div className={`max-w-[80%] rounded-2xl px-3 py-2 text-sm ${mine ? "bg-brand-600 text-white" : "bg-slate-100 text-slate-900"}`}>
                  <p className="whitespace-pre-wrap break-words">{m.message_text}</p>
                  <p className={`mt-1 text-[10px] ${mine ? "text-white/70" : "text-slate-500"}`}>
                    {new Date(m.timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                    {mine && ` · ${m.delivery_status === "READ" ? "read" : "sent"}`}
                  </p>
                </div>
              </div>
            );
          })}
          <div ref={bottom} />
        </div>
        <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) send.mutate(text.trim()); }}>
          <input value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} placeholder="Write a message…"
            aria-label="Message" className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          <Button type="submit" loading={send.isPending} disabled={!text.trim()}>Send</Button>
        </form>
        <ErrorBanner error={send.error} />
      </Card>
    </div>
  );
}
