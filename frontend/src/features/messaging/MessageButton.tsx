// "Message the host / guest": opens (or re-opens: it is idempotent) the conversation and goes to it.
import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import { useAuth } from "../../app/AuthContext";
import { Button, ErrorBanner } from "../../shared/ui";
import { openThread } from "./api";

export function MessageButton({ propertyId, otherUserId, reservationId, label }: {
  propertyId: string; otherUserId: string; reservationId?: string; label?: string;
}) {
  const { session } = useAuth();
  const navigate = useNavigate();
  const open = useMutation({
    mutationFn: () => openThread(propertyId, otherUserId, reservationId),
    onSuccess: (t) => navigate(`/messages/${t.thread_id}`),
  });
  if (!session) return null;
  return (
    <>
      <Button variant="secondary" loading={open.isPending} onClick={() => open.mutate()}>
        {label ?? (session.role === "guest" ? "Message host" : "Message guest")}
      </Button>
      {open.error && <ErrorBanner error={open.error} />}
    </>
  );
}
