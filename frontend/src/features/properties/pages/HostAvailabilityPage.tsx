import { Placeholder } from "../../../shared/ui";

// Owner B: replace this placeholder (main.md Phase 2).
export default function HostAvailabilityPage() {
  return (
    <Placeholder
      title="Availability"
      owner="B"
      phase={2}
      todo={[
        "Calendar of blocks + taken ranges",
        "Block / unblock dates (POST /properties/availability)",
      ]}
    />
  );
}
