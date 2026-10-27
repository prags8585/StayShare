import { Placeholder } from "../../../shared/ui";

// Owner C: replace this placeholder (main.md Phase 3).
export default function TripDetailPage() {
  return (
    <Placeholder
      title="Trip"
      owner="C"
      phase={3}
      todo={[
        "Reservation detail, price breakdown, status history, cancel",
        "Shows PROCESSING until the worker decides",
      ]}
    />
  );
}
