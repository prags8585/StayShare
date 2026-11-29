// AI assistant API + live debate stream (main.md 8.4, owner E).
import { useEffect, useReducer, useRef } from "react";

import { apiGet, apiPost, getToken } from "../../shared/api";
import type { AiStreamFrame, AiTaskStatus } from "../../shared/types";

export interface Debug { delay_agent?: string; delay_ms?: number; invalid_agent?: string; reflection_off?: boolean }

export interface RankedItem {
  property_id: string; score: number; reasons: string[]; evidence: { source: string; ref: string }[];
  nightly_price?: number; risk?: number; severity?: string; hidden_gem?: boolean; match?: number;
}
export interface Opinion {
  task_id: string; agent: string; agent_version: string; ranking: RankedItem[]; confidence: number;
  reflection: { checks: Record<string, unknown>; outcome: "KEPT" | "REVISED" }; candidates?: number;
}
export interface Challenge {
  challenge_id: string; to_agent: string; kind: "EXPLAIN" | "DEFEND" | "FAIRNESS"; question: string;
  about_property_ids: string[];
}
export interface Vote { choice: "KEEP" | "SWITCH" | "ABSTAIN"; property_id?: string | null; reason: string }
export interface Dissent { agent: string; preferred_property_id: string; vote: string; reason: string }
export interface PropertyInfo {
  property_id: string; title: string; city: string; neighborhood: string | null; property_type: string;
  nightly_price: number; rating: number | null; review_count: number; capacity: number;
}
export interface Verdict {
  outcome: "CONSENSUS" | "RESOLVED_BY_RULE" | "PARTIAL"; recommended_property_id: string; top10: string[];
  vote_tally: Record<string, number>; decision_rule: string; dissent: Dissent[]; missing_agents: string[];
  rejected_alternative: { property_id: string | null; why_lower: string }; confidence: number; reasons: string[];
  risks: string[]; dropped_high_risk?: string[];
}
export interface CoachTip { kind: string; text: string; matches: number; change: Record<string, unknown> }
export interface AiResult extends Verdict {
  task_id: string; explanation_text: string; measured_evidence: Record<string, unknown>[]; status: string;
  properties: Record<string, PropertyInfo>; check_in?: string; check_out?: string; guests?: number;
  approval?: { decision: string; reason?: string | null; edited_property_id?: string | null } | null;
  trace_id?: string; coach?: CoachTip[];
}
export interface PlanStep {
  step_no: number; name: string; agent: string; depends_on: number[]; input: string; expected_output: string;
  status: "PENDING" | "RUNNING" | "DONE" | "FAILED" | "SKIPPED"; note: string | null;
}
export interface Plan { plan_id: string; steps: PlanStep[]; revisions: { at: string; change: string; reason: string }[] }
export interface Requirements {
  city?: string | null; check_in?: string; check_out?: string; nights?: number; guests?: number;
  max_nightly_price?: number | null; required_amenities?: string[]; min_rating?: number | null;
  property_types?: string[]; purpose?: string | null;
}
export interface TaskView {
  task_id: string; trace_id: string; status: AiTaskStatus; request_text: string; plan: Plan | null;
  agents_published: string[]; missing_agents: string[]; parsed_request?: Requirements; parser_method?: string;
  failure?: string | null; created_at?: string; coach?: CoachTip[];
}

export const createRequest = (body: { request_text: string; check_in?: string; check_out?: string; debug?: Debug }) =>
  apiPost<{ task_id: string; trace_id: string; status: AiTaskStatus }>("/ai/requests", body);
export const getTask = (taskId: string) => apiGet<TaskView>(`/ai/tasks/${taskId}`);
export const getResult = (taskId: string) => apiGet<AiResult>(`/ai/results/${taskId}`);
export const approve = (taskId: string, body: { edited_property_id?: string; reason?: string }) =>
  apiPost<{ decision: string }>(`/ai/tasks/${taskId}/approve`, body);
export const reject = (taskId: string, reason: string) =>
  apiPost<{ decision: string }>(`/ai/tasks/${taskId}/reject`, { reason });
export const getProperty = (property_id: string) => apiPost<PropertyInfo>("/properties/get", { property_id });

// ------------------------------------------------------------------ live debate state, folded from stream frames

export interface TimelineEntry { at: string; type: string; agent?: string | null; text: string; latencyMs?: number }

export interface DebateState {
  connected: boolean; status?: AiTaskStatus; failure?: string | null; plan?: Plan; requirements?: Requirements;
  parserMethod?: string; deadlineAt?: string | null; candidates?: number;
  opinions: Record<string, Opinion>; reflections: Record<string, { outcome: string; note?: string }>;
  disagreement?: { value: number; top1_by_agent: Record<string, string | null>; top1_differs: boolean };
  challenges: Challenge[]; responses: Record<string, { challenge_id: string; answer: string }[]>;
  votes: Record<string, Vote>; verdict?: Verdict; explanation?: { explanation_text: string; method?: string };
  result?: AiResult; timeouts: { agent: string; round: string; reason: string }[];
  rejected: { agent: string; round: string; reason: string }[]; missing: string[]; timeline: TimelineEntry[];
}

const initial: DebateState = {
  connected: false, opinions: {}, reflections: {}, challenges: [], responses: {}, votes: {}, timeouts: [],
  rejected: [], missing: [], timeline: [],
};

type Action = { kind: "frame"; f: AiStreamFrame & { event_ts?: string } } | { kind: "conn"; up: boolean };

function describe(f: AiStreamFrame): string {
  const d = f.data as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  switch (f.type) {
    case "status": return d.kind === "PARSED" ? `parsed request (${d.parser_method})`
      : d.kind === "REFLECTION" ? `reflection: ${d.outcome}` : `status ${d.status}`;
    case "plan": return "plan updated";
    case "opinion": return `round 0 opinion (${(d.ranking ?? []).length} ranked)`;
    case "challenge": return `round 1: ${(d.challenges ?? []).length} challenge(s), disagreement ${
      d.disagreement?.value?.toFixed?.(2) ?? "?"}`;
    case "response": return `answered ${(d.responses ?? []).length} challenge(s)`;
    case "vote": return `round 2 vote: ${d.vote?.choice}`;
    case "verdict": return `verdict: ${d.outcome}`;
    case "explanation": return "explanation written";
    case "result": return "result ready for approval";
    case "timeout": return `timeout: ${d.reason}`;
    case "rejected_output": return `output rejected: ${d.reason}`;
    default: return f.type;
  }
}

function reduce(s: DebateState, a: Action): DebateState {
  if (a.kind === "conn") return { ...s, connected: a.up };
  const f = a.f;
  const d = f.data as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  const agent = f.agent ?? undefined;
  const latency = f.event_ts ? Date.parse(f.ts) - Date.parse(f.event_ts) : undefined;
  const timeline = f.type === "plan" || (f.type === "status" && !d.kind && d.status === s.status)
    ? s.timeline
    : [...s.timeline, { at: f.event_ts ?? f.ts, type: f.type, agent, text: describe(f), latencyMs: latency }];
  const n = { ...s, timeline };
  switch (f.type) {
    case "status":
      if (d.kind === "PARSED") return { ...n, requirements: d.requirements, parserMethod: d.parser_method };
      if (d.kind === "REFLECTION" && agent) return { ...n, reflections: { ...s.reflections, [agent]: d as { outcome: string; note?: string } } };
      return { ...n, status: d.status, failure: d.failure, deadlineAt: d.deadline_at, missing: d.missing_agents ?? [],
        requirements: d.parsed_request ?? s.requirements, candidates: d.candidates ?? s.candidates,
        disagreement: d.disagreement ?? s.disagreement };
    case "plan": return { ...n, plan: d as Plan };
    case "opinion": return agent ? { ...n, opinions: { ...s.opinions, [agent]: d as Opinion } } : n;
    case "challenge": return { ...n, challenges: d.challenges ?? [], disagreement: d.disagreement };
    case "response": return agent ? { ...n, responses: { ...s.responses, [agent]: d.responses } } : n;
    case "vote": return agent ? { ...n, votes: { ...s.votes, [agent]: d.vote as Vote },
      responses: d.responses ? { ...s.responses, [agent]: d.responses } : s.responses } : n;
    case "verdict": return { ...n, verdict: d as Verdict };
    case "explanation": return { ...n, explanation: d as { explanation_text: string; method?: string } };
    case "result": return { ...n, result: d as AiResult };
    case "timeout": return s.timeouts.some((t) => t.agent === agent && t.round === f.round && t.reason === d.reason) ? n
      : { ...n, timeouts: [...s.timeouts, { agent: agent ?? "?", round: String(f.round), reason: d.reason }] };
    case "rejected_output":
      return { ...n, rejected: [...s.rejected, { agent: agent ?? "?", round: String(f.round), reason: d.reason }] };
    default: return n;
  }
}

/** Opens WS /ai/tasks/{id}/stream (through the Vite proxy -> gateway) and folds every frame into DebateState.
 *  Reconnects with backoff; the server replays the whole debate on connect, so nothing is lost. */
export function useDebateStream(taskId: string): DebateState {
  const [state, dispatch] = useReducer(reduce, initial);
  const retry = useRef(0);
  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: number | undefined;
    let closed = false;
    const open = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/ai/tasks/${taskId}/stream?token=${
        encodeURIComponent(getToken() ?? "")}`);
      ws.onopen = () => { retry.current = 0; dispatch({ kind: "conn", up: true }); };
      ws.onmessage = (m) => {
        try { dispatch({ kind: "frame", f: JSON.parse(m.data) }); } catch { /* ignore a bad frame */ }
      };
      ws.onclose = (e) => {
        dispatch({ kind: "conn", up: false });
        if (closed || e.code >= 4400) return; // 4401/4403/4404: not allowed or unknown task, do not retry
        timer = window.setTimeout(open, Math.min(10_000, 500 * 2 ** retry.current++));
      };
    };
    open();
    return () => { closed = true; if (timer) window.clearTimeout(timer); ws?.close(); };
  }, [taskId]);
  return state;
}
