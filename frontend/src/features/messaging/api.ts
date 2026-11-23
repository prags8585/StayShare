// Typed calls for messaging-service (main.md 8.4). Every send carries an Idempotency-Key: reuse it on a retry.
import { apiPost } from "../../shared/api";
import type { Message, Thread } from "../../shared/types";

export interface ThreadView extends Thread {
  property_title?: string | null;
  other?: { user_id: string; role: "guest" | "host"; name: string } | null;
  unread_count: number;
}

export const openThread = (property_id: string, other_user_id: string, reservation_id?: string) =>
  apiPost<ThreadView>("/threads/open", { property_id, other_user_id, reservation_id });

export const getThread = (thread_id: string) => apiPost<ThreadView>("/threads/get", { thread_id });

export const threadsByUser = (user_id: string) => apiPost<{ items: ThreadView[] }>("/threads/byUser", { user_id });

export const listMessages = (thread_id: string, before?: string) =>
  apiPost<{ items: Message[]; has_more: boolean }>("/messages/list", { thread_id, before, limit: 50 });

export const sendMessage = (thread_id: string, message_text: string, idempotencyKey: string) =>
  apiPost<Message>("/messages/send", { thread_id, message_text }, { idempotencyKey });

export const markRead = (thread_id: string, up_to_message_id: string) =>
  apiPost<{ updated: number }>("/messages/markRead", { thread_id, up_to_message_id });
