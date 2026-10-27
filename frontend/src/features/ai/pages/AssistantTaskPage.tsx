import { Placeholder } from "../../../shared/ui";

// Owner E: replace this placeholder (main.md Phase 5).
export default function AssistantTaskPage() {
  return (
    <Placeholder
      title="Live debate"
      owner="E"
      phase={5}
      todo={[
        "WS /ai/tasks/{id}/stream: plan, opinions, challenges, votes",
        "Verdict + dissent + missing agents",
        "Approve / edit / reject (human in the loop)",
      ]}
    />
  );
}
