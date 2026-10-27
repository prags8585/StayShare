import { Placeholder } from "../../../shared/ui";

// Owner B: replace this placeholder (main.md Phase 2).
export default function ProfilePage() {
  return (
    <Placeholder
      title="Profile"
      owner="B"
      phase={2}
      todo={[
        "View + edit own guest/host profile (/guests/get|update, /hosts/...)",
        "Delete guest account (soft delete)",
      ]}
    />
  );
}
