import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import { Badge, Card, EmptyState, ErrorBanner, PageHeader } from "../../../shared/ui";
import { useLiveChannel } from "../../../shared/ws";
import { LiveToast } from "../../realtime";
import { threadsByUser } from "../api";

export default function InboxPage() {
  const { session } = useAuth();
  const qc = useQueryClient();
  const threads = useQuery({ queryKey: ["threads", session?.id], queryFn: () => threadsByUser(session!.id), enabled: Boolean(session) });
  // a message for me arrives on user:<me>: reorder the list and bump the unread badge without a refresh
  useLiveChannel(session ? `user:${session.actorId}` : null, (push) => {
    if (push.event_type === "message.sent") qc.invalidateQueries({ queryKey: ["threads"] });
  });

  const items = threads.data?.items ?? [];
  return (
    <div className="mx-auto max-w-2xl">
      <LiveToast />
      <PageHeader title="Messages" subtitle="Conversations about stays" />
      <ErrorBanner error={threads.error} />
      {threads.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {threads.data && items.length === 0 && (
        <EmptyState title="No conversations yet"
          hint={session?.role === "guest" ? "Open a property and choose “Message host”." : "Guests who message you will show up here."} />
      )}
      <div className="space-y-2">
        {items.map((t) => (
          <Link key={t.thread_id} to={`/messages/${t.thread_id}`} className="block">
            <Card className="transition-colors hover:border-brand-500">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-medium">{t.other?.name ?? "Conversation"}
                    <span className="ml-2 text-xs font-normal text-slate-500">{t.property_title}</span></p>
                  <p className={`truncate text-sm ${t.unread_count ? "font-medium text-slate-900" : "text-slate-500"}`}>
                    {t.last_message_preview ?? "No messages yet"}
                  </p>
                </div>
                <div className="flex flex-col items-end gap-1 whitespace-nowrap text-xs text-slate-500">
                  {t.last_message_at && <time>{new Date(t.last_message_at).toLocaleString()}</time>}
                  {t.unread_count > 0 && <Badge tone="blue">{t.unread_count} new</Badge>}
                </div>
              </div>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  );
}
