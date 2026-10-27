import { Placeholder } from "../../../shared/ui";

// Owner B: replace this placeholder (main.md Phase 2).
export default function PropertyDetailPage() {
  return (
    <Placeholder
      title="Property"
      owner="B"
      phase={2}
      todo={[
        "POST /properties/get + amenities, host summary",
        "useLiveChannel('property:<id>') to grey out taken dates",
        "Embed <PropertyReviews> (D) and booking form (C)",
        "Report property.viewed via /events/ingest",
      ]}
    />
  );
}
