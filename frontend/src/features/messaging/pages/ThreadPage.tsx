import { Placeholder } from "../../../shared/ui";

// Owner D: replace this placeholder (main.md Phase 4).
export default function ThreadPage() {
  return (
    <Placeholder
      title="Conversation"
      owner="D"
      phase={4}
      todo={[
        "POST /messages/list + /messages/send",
        "Live via useLiveChannel('thread:<id>')",
      ]}
    />
  );
}
