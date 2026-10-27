import { Placeholder } from "../../../shared/ui";

// Owner B: replace this placeholder (main.md Phase 2).
export default function HostListingEditPage() {
  return (
    <Placeholder
      title="Edit listing"
      owner="B"
      phase={2}
      todo={[
        "Create (/host/listings/new) or update with version",
        "Show 409 VERSION_CONFLICT clearly",
      ]}
    />
  );
}
