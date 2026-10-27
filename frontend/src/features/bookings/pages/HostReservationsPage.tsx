import { Placeholder } from "../../../shared/ui";

// Owner C: replace this placeholder (main.md Phase 3).
export default function HostReservationsPage() {
  return (
    <Placeholder
      title="Reservation requests"
      owner="C"
      phase={3}
      todo={[
        "POST /bookings/byProperty for each listing",
        "Approve / decline / cancel with Idempotency-Key",
      ]}
    />
  );
}
