// Typed calls for review-service (main.md 8.4). /reviews/create needs an Idempotency-Key: reuse it on a retry.
import { apiPost } from "../../shared/api";
import type { Paged, Review } from "../../shared/types";

export interface ReviewView extends Review {
  response_datetime?: string | null;
  guest_name?: string | null;
  property_title?: string | null;
}
export type ReviewPage = Paged<ReviewView> & { avg_rating?: number | null };

export const createReview = (reservation_id: string, rating: number, review_text: string, idempotencyKey: string) =>
  apiPost<ReviewView>("/reviews/create", { reservation_id, rating, review_text }, { idempotencyKey });

export const reviewsByProperty = (property_id: string, page = 1, page_size = 10) =>
  apiPost<ReviewPage>("/reviews/byProperty", { property_id, page, page_size });

export const reviewsByHost = (host_id: string, unanswered_only: boolean) =>
  apiPost<ReviewPage>("/reviews/byHost", { host_id, unanswered_only, page_size: 50 });

export const reviewForReservation = (reservation_id: string) =>
  apiPost<ReviewView>("/reviews/byReservation", { reservation_id });

export const respondToReview = (review_id: string, response_text: string) =>
  apiPost<ReviewView>("/reviews/respond", { review_id, response_text });
