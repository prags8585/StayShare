import { Placeholder } from "../../../shared/ui";

// Owner C: replace this placeholder (main.md Phase 3).
export default function TripsPage() {
  return (
    <Placeholder
      title="Trips"
      owner="C"
      phase={3}
      todo={[
        "Upcoming / past / cancelled (POST /bookings/byGuest)",
        "Live status via useLiveChannel('user:<me>')",
      ]}
    />
  );
}
