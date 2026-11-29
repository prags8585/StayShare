import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { Button, Card, DateRangePicker, ErrorBanner, PageHeader } from "../../../shared/ui";
import { createRequest, type Debug } from "../api";

const EXAMPLES = [
  "I need a two-night stay in San Jose for two people, under $250 per night, with parking and a kitchen, rating 4.5+",
  "Family trip to San Diego for 4 people, 3 nights, under $400 a night, with a washer and a pool",
  "Business trip to San Francisco, 2 nights, need wifi and a workspace, under $300",
  "Cheap weekend in Oakland for a student, under $120",
];

const FAULTS: { label: string; debug?: Debug; hint: string }[] = [
  { label: "None", hint: "normal debate" },
  { label: "Slow risk agent", debug: { delay_agent: "risk", delay_ms: 120000 },
    hint: "risk answers after 120 s: the chair times out at the round-0 deadline and finishes without it" },
  { label: "Invalid matcher output", debug: { invalid_agent: "matcher" },
    hint: "the matcher publishes nonsense: the harness rejects it and the debate continues" },
  { label: "Reflection off", debug: { reflection_off: true }, hint: "agents skip their reflection check" },
];

export default function AssistantPage() {
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [range, setRange] = useState({ checkIn: "", checkOut: "" });
  const [fault, setFault] = useState(0);
  const create = useMutation({
    mutationFn: () => createRequest({
      request_text: text.trim(), check_in: range.checkIn || undefined,
      check_out: range.checkIn && range.checkOut ? range.checkOut : undefined, debug: FAULTS[fault].debug,
    }),
    onSuccess: (r) => navigate(`/assistant/${r.task_id}`),
  });
  const submit = (e: FormEvent) => { e.preventDefault(); if (text.trim().length >= 3) create.mutate(); };

  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader title="AI booking assistant"
        subtitle="Describe your trip. Three AI agents rank homes on their own, debate where they disagree, and a chair
          recommends one. You decide: nothing is booked until you approve." />
      <Card>
        <form onSubmit={submit} className="space-y-4">
          <label className="block">
            <span className="text-sm font-medium">What are you looking for?</span>
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={4} maxLength={2000}
              placeholder={EXAMPLES[0]}
              className="mt-1 w-full rounded-lg border border-slate-300 p-3 text-sm focus:border-brand-500 focus:outline-none" />
          </label>
          <div className="flex flex-wrap gap-2">
            {EXAMPLES.map((ex) => (
              <button type="button" key={ex} onClick={() => setText(ex)}
                className="rounded-full border border-slate-200 px-3 py-1 text-xs text-slate-600 hover:bg-slate-50">
                {ex.length > 60 ? ex.slice(0, 57) + "…" : ex}
              </button>
            ))}
          </div>
          <div>
            <span className="text-sm font-medium">Dates (optional, otherwise taken from your text or two weeks out)</span>
            <div className="mt-1"><DateRangePicker checkIn={range.checkIn} checkOut={range.checkOut} onChange={setRange} /></div>
          </div>
          <details className="rounded-lg border border-dashed border-slate-300 p-3">
            <summary className="cursor-pointer text-sm text-slate-600">Demo: inject a fault (PDF 7.5.5, 13.10)</summary>
            <div className="mt-2 space-y-1">
              {FAULTS.map((f, i) => (
                <label key={f.label} className="flex items-start gap-2 text-sm">
                  <input type="radio" checked={fault === i} onChange={() => setFault(i)} className="mt-1" />
                  <span><b>{f.label}</b> <span className="text-slate-500">— {f.hint}</span></span>
                </label>
              ))}
            </div>
          </details>
          <ErrorBanner error={create.error} />
          <Button type="submit" loading={create.isPending} disabled={text.trim().length < 3}>Ask the agents</Button>
        </form>
      </Card>
    </div>
  );
}
