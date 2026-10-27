import { Placeholder } from "../../../shared/ui";

// Owner B: replace this placeholder (main.md Phase 2).
export default function SearchPage() {
  return (
    <Placeholder
      title="Search stays"
      owner="B"
      phase={2}
      todo={[
        "Filters: city, dates, guests, price, type, amenities, rating",
        "POST /properties/search, show X-Cache header in a debug badge",
        "Save / unsave from results",
      ]}
    />
  );
}
