// <PropertyReviews propertyId> : the reviews list for a property page (main.md Phase 4: used by PropertyDetailPage).
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { Button, Card, ErrorBanner } from "../../shared/ui";
import { reviewsByProperty } from "./api";

export function RatingStars({ rating }: { rating: number }) {
  return (
    <span aria-label={`${rating} out of 5`} className="text-amber-500">
      {"★".repeat(rating)}<span className="text-slate-300">{"★".repeat(5 - rating)}</span>
    </span>
  );
}

export function PropertyReviews({ propertyId }: { propertyId: string }) {
  const [page, setPage] = useState(1);
  const q = useQuery({ queryKey: ["reviews", propertyId, page], queryFn: () => reviewsByProperty(propertyId, page, 5) });
  const d = q.data;
  const pages = d ? Math.max(1, Math.ceil(d.total / d.page_size)) : 1;

  return (
    <Card title={d && d.total > 0 ? `Reviews · ★ ${d.avg_rating?.toFixed(2)} (${d.total})` : "Reviews"}>
      <ErrorBanner error={q.error} />
      {q.isLoading && <p className="text-sm text-slate-500">Loading reviews…</p>}
      {d && d.total === 0 && <p className="text-sm text-slate-500">No reviews yet.</p>}
      <ul className="divide-y divide-slate-100">
        {d?.items.map((r) => (
          <li key={r.review_id} className="py-3">
            <div className="flex items-center justify-between text-sm">
              <span className="font-medium">{r.guest_name ?? "Guest"}</span>
              <time className="text-xs text-slate-500">{new Date(r.created_datetime).toLocaleDateString()}</time>
            </div>
            <RatingStars rating={r.rating} />
            <p className="mt-1 text-sm text-slate-700">{r.review_text}</p>
            {r.response_text && (
              <blockquote className="mt-2 border-l-2 border-brand-500 bg-slate-50 p-2 text-sm text-slate-700">
                <p className="text-xs font-medium text-slate-500">Response from the host</p>
                {r.response_text}
              </blockquote>
            )}
          </li>
        ))}
      </ul>
      {pages > 1 && (
        <div className="mt-2 flex items-center justify-between text-sm">
          <Button variant="ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
          <span className="text-slate-500">Page {page} of {pages}</span>
          <Button variant="ghost" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button>
        </div>
      )}
    </Card>
  );
}
