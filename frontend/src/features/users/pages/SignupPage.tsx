import { Placeholder } from "../../../shared/ui";

// Owner B: replace this placeholder (main.md Phase 2).
export default function SignupPage() {
  return (
    <Placeholder
      title="Sign up"
      owner="B"
      phase={2}
      todo={[
        "Guest or host signup form -> POST /guests/create or /hosts/create",
        "Then log in automatically",
      ]}
    />
  );
}
