import { Placeholder } from "../../../shared/ui";

// Owner B: replace this placeholder (main.md Phase 2).
export default function SavedPage() {
  return (
    <Placeholder
      title="Saved stays"
      owner="B"
      phase={2}
      todo={[
        "POST /properties/saved",
      ]}
    />
  );
}
