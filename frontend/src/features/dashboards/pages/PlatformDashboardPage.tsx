import { Placeholder } from "../../../shared/ui";

// Owner A: replace this placeholder (main.md Phase 6).
export default function PlatformDashboardPage() {
  return (
    <Placeholder
      title="Platform dashboard"
      owner="A"
      phase={6}
      todo={[
        "Events by topic, consumer lag, throughput",
        "Errors/retries, DLQ count, rejected envelopes",
      ]}
    />
  );
}
