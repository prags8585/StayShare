import { useMutation, useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ApiError, newId } from "../../../shared/api";
import { Button, Card, ErrorBanner, PageHeader } from "../../../shared/ui";
import { getBooking, isProcessing } from "../../bookings/api";
import { createReview, reviewForReservation } from "../api";
import { RatingStars } from "../PropertyReviews";

export default function NewReviewPage() {
  const { reservationId = "" } = useParams();
  const [rating, setRating] = useState(5);
  const [text, setText] = useState("");
  // one key per distinct review: a double click or a retry after a 503 cannot create a second one
  const key = useMemo(() => newId(), [rating, text]); // eslint-disable-line react-hooks/exhaustive-deps

  const res = useQuery({ queryKey: ["booking", reservationId], queryFn: () => getBooking(reservationId) });
  const existing = useQuery({
    queryKey: ["review-of", reservationId],
    queryFn: () => reviewForReservation(reservationId),
    retry: false,
  });
  const create = useMutation({
    mutationFn: () => createReview(reservationId, rating, text.trim(), key),
    onSuccess: () => existing.refetch(),
  });

  const r = res.data && !isProcessing(res.data) ? res.data : null;
  const already = existing.data;
  const gone = existing.error instanceof ApiError && existing.error.status === 404;

  return (
    <div className="mx-auto max-w-xl">
      <PageHeader title="Review your stay" subtitle={r ? `${r.property_title} · ${r.check_in} to ${r.check_out}` : undefined}
        actions={<Link to="/trips"><Button variant="ghost">My trips</Button></Link>} />
      <ErrorBanner error={res.error} />
      {already ? (
        <Card title={create.isSuccess ? "Thank you! Your review is published" : "You already reviewed this stay"}>
          <RatingStars rating={already.rating} />
          <p className="mt-1 text-sm">{already.review_text}</p>
          {already.response_text && <p className="mt-2 border-l-2 border-brand-500 pl-2 text-sm text-slate-600">Host: {already.response_text}</p>}
        </Card>
      ) : (
        gone && (
          <Card>
            <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
              <fieldset>
                <legend className="mb-1 text-sm font-medium">Rating</legend>
                <div className="flex gap-1" role="radiogroup" aria-label="Rating">
                  {[1, 2, 3, 4, 5].map((n) => (
                    <button key={n} type="button" role="radio" aria-checked={rating === n} aria-label={`${n} star${n > 1 ? "s" : ""}`}
                      onClick={() => setRating(n)} className={`text-3xl ${n <= rating ? "text-amber-500" : "text-slate-300"}`}>★</button>
                  ))}
                </div>
              </fieldset>
              <label className="block text-sm font-medium">
                Your review
                <textarea value={text} onChange={(e) => setText(e.target.value)} rows={5} maxLength={2000} required
                  placeholder="What was it like? Was the listing accurate?"
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-normal" />
              </label>
              <ErrorBanner error={create.error} />
              <Button type="submit" loading={create.isPending} disabled={!text.trim()}>Publish review</Button>
            </form>
          </Card>
        )
      )}
    </div>
  );
}
