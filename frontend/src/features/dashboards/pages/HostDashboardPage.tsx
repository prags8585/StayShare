import { Placeholder } from "../../../shared/ui";

// Owner A: replace this placeholder (main.md Phase 6).
export default function HostDashboardPage() {
  return (
    <Placeholder
      title="Host dashboard"
      owner="A"
      phase={6}
      todo={[
        "Funnel, occupancy, avg nightly price, revenue trend",
        "Cancellations, rating trend, response time",
      ]}
    />
  );
}
