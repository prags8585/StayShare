import { Placeholder } from "../../../shared/ui";

// Owner E: replace this placeholder (main.md Phase 5).
export default function AssistantPage() {
  return (
    <Placeholder
      title="AI booking assistant"
      owner="E"
      phase={5}
      todo={[
        "Request box -> POST /ai/requests -> /assistant/:taskId",
      ]}
    />
  );
}
