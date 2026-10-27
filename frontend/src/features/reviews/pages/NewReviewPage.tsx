import { Placeholder } from "../../../shared/ui";

// Owner D: replace this placeholder (main.md Phase 4).
export default function NewReviewPage() {
  return (
    <Placeholder
      title="Write a review"
      owner="D"
      phase={4}
      todo={[
        "Rating 1-5 + text, POST /reviews/create",
      ]}
    />
  );
}
