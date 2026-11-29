import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { apiGet, apiPost } from "../../../shared/api";
import { Badge, Button, Card, ErrorBanner, PageHeader } from "../../../shared/ui";

interface Version {
  version: string; agent: string; status: "ACTIVE" | "CANDIDATE" | "RETIRED"; config: Record<string, unknown>;
  metrics?: Record<string, unknown>; approved_by?: string;
}

/** How the AI ranks listings, and the human gate for every change to it (PDF 7.5.4: no automatic promotion). */
export default function HostAssistantPage() {
  const qc = useQueryClient();
  const versions = useQuery({ queryKey: ["ai-versions"], queryFn: () => apiGet<Version[]>("/ai/versions") });
  const [by, setBy] = useState("");
  const act = useMutation({
    mutationFn: ({ v, action }: { v: string; action: "promote" | "rollback" }) =>
      apiPost(`/ai/versions/${v}/${action}`, { approved_by: by }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ai-versions"] }),
  });
  const tone = { ACTIVE: "green", CANDIDATE: "yellow", RETIRED: "gray" } as const;

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <PageHeader title="How the AI assistant treats your listings"
        subtitle="Guests can ask an AI assistant for a recommendation. This is exactly how it decides." />
      <Card title="The debate, in plain words">
        <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">
          <li><b>Matching agent</b> ranks listings that fit the dates, city and guests by budget, amenities, rating and location.</li>
          <li><b>Risk agent</b> lowers listings with recent complaints in reviews, host cancellations, unusual prices or slow replies, and shows the evidence.</li>
          <li><b>Fairness auditor</b> ignores review count and popularity, and speaks up for well-rated listings with few reviews.</li>
          <li>The <b>chair</b> challenges agents that disagree. If no listing gets a majority of votes, it drops HIGH-risk listings and picks the best 50 % fit + 50 % safety; a tie goes to the lower price.</li>
          <li>A guest always approves, edits or rejects. <b>The AI never books, messages you or changes your calendar.</b></li>
        </ul>
      </Card>
      <Card title="Agent versions (self-improvement needs a human)">
        <p className="mb-3 text-sm text-slate-500">New versions are proposed from guest feedback and benchmarked, but only
          become active when a person approves them. Old versions are kept for rollback.</p>
        <label className="mb-3 block text-sm">
          <span className="font-medium">Your name (recorded as approver)</span>
          <input value={by} onChange={(e) => setBy(e.target.value)} className="mt-1 w-64 rounded-lg border border-slate-300 p-2 text-sm" />
        </label>
        <ErrorBanner error={versions.error ?? act.error} />
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-slate-400"><tr><th>version</th><th>agent</th><th>status</th><th>approved by</th><th /></tr></thead>
          <tbody>
            {(versions.data ?? []).map((v) => (
              <tr key={v.version} className="border-t align-top">
                <td className="py-2 font-mono">{v.version}
                  <details><summary className="cursor-pointer text-xs text-slate-400">config</summary>
                    <pre className="text-xs">{JSON.stringify(v.config, null, 1)}</pre></details></td>
                <td>{v.agent}</td>
                <td><Badge tone={tone[v.status]}>{v.status}</Badge></td>
                <td className="text-xs">{v.approved_by}</td>
                <td className="space-x-1 text-right">
                  {v.status !== "ACTIVE" && <Button variant="secondary" disabled={by.length < 2} loading={act.isPending}
                    onClick={() => act.mutate({ v: v.version, action: "promote" })}>Promote</Button>}
                  {v.status === "ACTIVE" && !v.version.endsWith("-v1") && <Button variant="secondary" disabled={by.length < 2}
                    loading={act.isPending} onClick={() => act.mutate({ v: v.version, action: "rollback" })}>Roll back</Button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
