// StayShare MongoDB collections + indexes (main.md Section 7.2). PROTECTED after Phase 1.
// Runs once when the mongo volume is first created (docker-entrypoint-initdb.d).
db = db.getSiblingDB("stayshare");

function ensure(name, indexes) {
  if (!db.getCollectionNames().includes(name)) db.createCollection(name);
  const res = db.runCommand({ createIndexes: name, indexes: indexes });
  if (!res.ok) throw new Error(`index creation failed for ${name}: ${tojson(res)}`);
}

// ---- owner D
ensure("reviews", [
  { key: { review_id: 1 }, unique: true, name: "uq_review_id" },
  { key: { reservation_id: 1 }, unique: true, name: "uq_review_reservation" },
  { key: { property_id: 1, created_datetime: -1 }, name: "ix_review_property" },
  { key: { host_id: 1 }, name: "ix_review_host" },
]);
ensure("message_threads", [
  { key: { thread_id: 1 }, unique: true, name: "uq_thread_id" },
  { key: { pair_key: 1 }, unique: true, name: "uq_thread_pair" },
  { key: { participant_ids: 1, last_message_at: -1 }, name: "ix_thread_participant" },
]);
ensure("messages", [
  { key: { thread_id: 1, timestamp: -1 }, name: "ix_msg_thread" },
  { key: { idempotency_key: 1 }, unique: true, name: "uq_msg_idem" },
]);

// ---- owner B
ensure("property_search", [
  { key: { property_id: 1 }, unique: true, name: "uq_ps_property" },
  { key: { status: 1, city: 1, nightly_price: 1 }, name: "ix_ps_search" },
  { key: { amenities: 1 }, name: "ix_ps_amenities" },
  { key: { location: "2dsphere" }, name: "ix_ps_geo" },
]);

// ---- owner A
ensure("event_log", [
  { key: { event_id: 1 }, unique: true, name: "uq_event_id" },
  { key: { trace_id: 1 }, name: "ix_event_trace" },
  { key: { event_type: 1, timestamp: -1 }, name: "ix_event_type_time" },
]);
ensure("traces", [
  { key: { trace_id: 1, timestamp: 1 }, name: "ix_trace_time" },
  { key: { service: 1, timestamp: -1 }, name: "ix_trace_service" },
]);

// ---- shared library
ensure("dlq_messages", [
  { key: { timestamp: -1 }, name: "ix_dlq_time" },
  { key: { reason: 1 }, name: "ix_dlq_reason" },
]);
ensure("processed_events", [
  { key: { consumer_group: 1, idempotency_key: 1 }, unique: true, name: "uq_processed" },
]);
ensure("http_idempotency", [
  { key: { endpoint: 1, idempotency_key: 1 }, unique: true, name: "uq_http_idem" },
]);

// ---- owner E
ensure("ai_tasks", [
  { key: { task_id: 1 }, unique: true, name: "uq_task_id" },
  { key: { trace_id: 1 }, unique: true, name: "uq_task_trace" },
  { key: { status: 1 }, name: "ix_task_status" },
]);
ensure("ai_plans", [
  { key: { plan_id: 1 }, unique: true, name: "uq_plan_id" },
  { key: { trace_id: 1 }, name: "ix_plan_trace" },
]);
ensure("debate_messages", [
  { key: { trace_id: 1, created_at: 1 }, name: "ix_debate_trace" },
  { key: { event_id: 1 }, unique: true, name: "uq_debate_event" },
]);
ensure("ai_feedback", [
  { key: { decision: 1 }, name: "ix_fb_decision" },
  { key: { trace_id: 1 }, name: "ix_fb_trace" },
]);
ensure("agent_versions", [
  { key: { version: 1 }, unique: true, name: "uq_agent_version" },
  { key: { agent: 1, status: 1 }, name: "ix_agent_status" },
]);
ensure("benchmark_runs", [
  { key: { configuration: 1, created_at: -1 }, name: "ix_bench_config" },
]);

print("stayshare mongo init complete");
