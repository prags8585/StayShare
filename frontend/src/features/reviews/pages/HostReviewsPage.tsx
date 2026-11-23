import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { useAuth } from "../../../app/AuthContext";
import { Button, Card, EmptyState, ErrorBanner, PageHeader } from "../../../shared/ui";
import { useLiveChannel } from "../../../shared/ws";
import { LiveToast } from "../../realtime";
import { respondToReview, reviewsByHost, type ReviewView } from "../api";
import { RatingStars } from "../PropertyReviews";

function ReviewRow({ r }: { r: ReviewView }) {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const respond = useMutation({
    mutationFn: () => respondToReview(r.review_id, text.trim()),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["host-reviews"] }),
  });
  return (
    <Card>
      <div className="flex items-start justify-between gap-3 text-sm">
        <div>
          <p className="font-medium">{r.guest_name ?? "Guest"} <span className="font-normal text-slate-500">on {r.property_title}</span></p>
          <RatingStars rating={r.rating} />
        </div>
        <time className="text-xs text-slate-500">{new Date(r.created_datetime).toLocaleDateString()}</time>
      </div>
      <p className="mt-2 text-sm">{r.review_text}</p>
      {r.response_text ? (
        <blockquote className="mt-3 border-l-2 border-brand-500 bg-slate-50 p-2 text-sm">
          <p className="text-xs font-medium text-slate-500">Your response</p>{r.response_text}
        </blockquote>
      ) : (
        <form className="mt-3 flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) respond.mutate(); }}>
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} maxLength={2000} aria-label="Response"
            placeholder="Reply publicly to this review" className="rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          <ErrorBanner error={respond.error} />
          <div><Button type="submit" loading={respond.isPending} disabled={!text.trim()}>Respond</Button></div>
        </form>
      )}
    </Card>
  );
}

export default function HostReviewsPage() {
  const { session } = useAuth();
  const qc = useQueryClient();
  const [onlyOpen, setOnlyOpen] = useState(false);
  const q = useQuery({
    queryKey: ["host-reviews", session?.id, onlyOpen],
    queryFn: () => reviewsByHost(session!.id, onlyOpen),
    enabled: Boolean(session),
  });
  // review.created arrives on user:<host>
  useLiveChannel(session ? `user:${session.actorId}` : null, (push) => {
    if (push.event_type === "review.created") qc.invalidateQueries({ queryKey: ["host-reviews"] });
  });

  return (
    <div className="mx-auto max-w-2xl">
      <LiveToast />
      <PageHeader title="Reviews of my listings" subtitle={q.data ? `${q.data.total} review${q.data.total === 1 ? "" : "s"}` : undefined}
        actions={<label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={onlyOpen} onChange={(e) => setOnlyOpen(e.target.checked)} /> Needs a response</label>} />
      <ErrorBanner error={q.error} />
      {q.data && q.data.items.length === 0 && <EmptyState title={onlyOpen ? "Nothing waiting for a response" : "No reviews yet"} />}
      <div className="space-y-3">{q.data?.items.map((r) => <ReviewRow key={r.review_id} r={r} />)}</div>
    </div>
  );
}
