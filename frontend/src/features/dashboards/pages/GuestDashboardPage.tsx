import { Placeholder } from "../../../shared/ui";

// Owner A: replace this placeholder (main.md Phase 6).
export default function GuestDashboardPage() {
  return (
    <Placeholder
      title="Guest dashboard"
      owner="A"
      phase={6}
      todo={[
        "Bookings over 30 days, status summary, saved activity",
        "Average match score, recommendation approvals",
      ]}
    />
  );
}
