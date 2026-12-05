"""Generates the JMeter plan + workload for the presentation comparison (slide 5): B / B+S / B+S+K / B+S+K+R.

    python perf/make_ai_plan.py     # writes perf/jmeter/ai_configs.jmx and perf/jmeter/ai_requests.tsv

Modes (JMeter property MODE):
  B   POST /ai/recommend?mode=B   synchronous; LLM parse + debate + LLM explanation inside the call; frontier model
  S   POST /ai/recommend?mode=S   + semantic cache (similar requests reuse LLM answers)
  K   POST /ai/requests + poll    + Kafka: 202 at once, the agents work asynchronously; the virtual user waits for the
                                  result like a real guest would (closed loop, same as the synchronous modes)
  KR  as K                        + model routing (simple requests to the small model)
Every virtual user: take the next request, wait for its recommendation (or the timeout), repeat until the duration ends.

Workload: the 50 benchmark requests + 2 deterministic paraphrases of each (150 texts, shuffled with a fixed seed).
The paraphrases are what a semantic cache is for; the share of repeats is a property of the workload and is reported.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).parent
REPO = HERE.parent

PARA = [
    [("under", "below"), ("people", "guests"), (" per night", " a night"), ("need ", "looking for ")],
    [("Business trip to", "Work trip in"), ("Family trip to", "Family holiday in"), (" nights", "-night stay"),
     ("Cheap stay in", "Cheap place in"), ("Group of", "A group of"), ("with ", "and ")],
]


def workload() -> list[tuple[str, str]]:
    reqs = json.loads((REPO / "eval" / "requests.json").read_text())
    rows = []
    for r in reqs:
        ci = r["check_in"]
        rows.append((r["request_text"], ci))
        for rules in PARA:
            t = r["request_text"]
            for a, b in rules:
                t = t.replace(a, b)
            rows.append((t, ci))
    random.Random(42).shuffle(rows)
    return rows


GROOVY = r'''
import java.net.http.*
import java.net.URI
import java.time.Duration
import groovy.json.*

def mode = props.get("MODE") ?: "B"
def base = (props.get("protocol") ?: "http") + "://" + vars.get("HOST") + ":" + vars.get("PORT")
def tok = props.get("TOKEN")
def timeoutS = Integer.parseInt(vars.get("TIMEOUT_S"))
// one HttpClient for the whole test: a client per sample leaks its thread pool (JMeter ran out of native threads)
def client = props.get("AI_HTTP_CLIENT")
if (client == null) {
  synchronized (props) {
    client = props.get("AI_HTTP_CLIENT")
    if (client == null) {
      // HTTP/1.1: the default h2c upgrade attempt on plain http:// lost the POST body behind nginx (400 "Field required")
      client = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).connectTimeout(Duration.ofSeconds(10))
        .executor(java.util.concurrent.Executors.newFixedThreadPool(32,
          { Runnable r -> def t = new Thread(r); t.setDaemon(true); t } as java.util.concurrent.ThreadFactory)).build()
      props.put("AI_HTTP_CLIENT", client)
    }
  }
}
def perf = [semantic_cache: mode != "B", routing: mode == "KR", tag: vars.get("TAG")]
def body = JsonOutput.toJson([request_text: vars.get("TEXT"), check_in: vars.get("CHECK_IN"), perf: perf])
def req = { String path -> HttpRequest.newBuilder(URI.create(base + path)).timeout(Duration.ofSeconds(timeoutS))
    .header("Content-Type", "application/json").header("Authorization", "Bearer " + tok) }
try {
  if (mode.startsWith("K")) {
    def r = client.send(req("/ai/requests").POST(HttpRequest.BodyPublishers.ofString(body)).build(),
                        HttpResponse.BodyHandlers.ofString())
    if (r.statusCode() != 202) { SampleResult.setSuccessful(false); SampleResult.setResponseCode("" + r.statusCode()); SampleResult.setResponseMessage(r.body().take(300)); return }
    def tid = new JsonSlurper().parseText(r.body()).task_id
    def deadline = System.currentTimeMillis() + timeoutS * 1000L
    def status = "QUEUED"
    while (System.currentTimeMillis() < deadline) {
      Thread.sleep(1000)
      def g = client.send(req("/ai/tasks/" + tid).GET().build(), HttpResponse.BodyHandlers.ofString())
      status = new JsonSlurper().parseText(g.body()).status
      if (status in ["AWAITING_APPROVAL", "FAILED", "TIMED_OUT"]) break
    }
    SampleResult.setResponseCode(status)
    SampleResult.setSuccessful(status == "AWAITING_APPROVAL")
  } else {
    def r = client.send(req("/ai/recommend?mode=" + mode).POST(HttpRequest.BodyPublishers.ofString(body)).build(),
                        HttpResponse.BodyHandlers.ofString())
    SampleResult.setResponseCode("" + r.statusCode())
    SampleResult.setSuccessful(r.statusCode() == 200)
    if (r.statusCode() != 200) SampleResult.setResponseMessage(r.body().take(300))
  }
} catch (Exception e) {
  SampleResult.setSuccessful(false)
  SampleResult.setResponseCode(e instanceof java.net.http.HttpTimeoutException ? "TIMEOUT" : e.getClass().getSimpleName())
}
'''


def plan() -> str:
    login = (HERE / "jmeter" / "search_cache.jmx").read_text()
    start = login.index("      <!-- 1. log in once")
    end = login.index("      <!-- 2. the measured load")
    head = '''<?xml version="1.0" encoding="UTF-8"?>
<!-- Generated by perf/make_ai_plan.py (do not edit by hand). Presentation slide 5: B / B+S / B+S+K / B+S+K+R.
     jmeter -n -t perf/jmeter/ai_configs.jmx -JMODE=B -Jthreads=100 -Jduration=180 -Jtag=run1 -l perf/results/ai-B.jtl -->
<jmeterTestPlan version="1.2" properties="5.0" jmeter="5.6.3">
  <hashTree>
    <TestPlan guiclass="TestPlanGui" testclass="TestPlan" testname="StayShare AI configurations" enabled="true">
      <boolProp name="TestPlan.serialize_threadgroups">true</boolProp>
      <elementProp name="TestPlan.user_defined_variables" elementType="Arguments" guiclass="ArgumentsPanel" testclass="Arguments" testname="vars" enabled="true">
        <collectionProp name="Arguments.arguments">
          <elementProp name="HOST" elementType="Argument"><stringProp name="Argument.name">HOST</stringProp><stringProp name="Argument.value">${__P(host,localhost)}</stringProp><stringProp name="Argument.metadata">=</stringProp></elementProp>
          <elementProp name="PORT" elementType="Argument"><stringProp name="Argument.name">PORT</stringProp><stringProp name="Argument.value">${__P(port,8080)}</stringProp><stringProp name="Argument.metadata">=</stringProp></elementProp>
          <elementProp name="TIMEOUT_S" elementType="Argument"><stringProp name="Argument.name">TIMEOUT_S</stringProp><stringProp name="Argument.value">${__P(timeout,120)}</stringProp><stringProp name="Argument.metadata">=</stringProp></elementProp>
          <elementProp name="TAG" elementType="Argument"><stringProp name="Argument.name">TAG</stringProp><stringProp name="Argument.value">${__P(tag,run)}</stringProp><stringProp name="Argument.metadata">=</stringProp></elementProp>
        </collectionProp>
      </elementProp>
    </TestPlan>
    <hashTree>
      <ConfigTestElement guiclass="HttpDefaultsGui" testclass="ConfigTestElement" testname="HTTP defaults (gateway)" enabled="true">
        <stringProp name="HTTPSampler.domain">${HOST}</stringProp>
        <stringProp name="HTTPSampler.port">${PORT}</stringProp>
        <stringProp name="HTTPSampler.protocol">${__P(protocol,http)}</stringProp>
        <stringProp name="HTTPSampler.connect_timeout">10000</stringProp>
        <stringProp name="HTTPSampler.response_timeout">30000</stringProp>
      </ConfigTestElement>
      <hashTree/>
      <HeaderManager guiclass="HeaderPanel" testclass="HeaderManager" testname="JSON headers" enabled="true">
        <collectionProp name="HeaderManager.headers">
          <elementProp name="" elementType="Header"><stringProp name="Header.name">Content-Type</stringProp><stringProp name="Header.value">application/json</stringProp></elementProp>
        </collectionProp>
      </HeaderManager>
      <hashTree/>
'''
    load = f'''      <ThreadGroup guiclass="ThreadGroupGui" testclass="ThreadGroup" testname="users" enabled="true">
        <stringProp name="ThreadGroup.on_sample_error">continue</stringProp>
        <elementProp name="ThreadGroup.main_controller" elementType="LoopController" guiclass="LoopControlPanel" testclass="LoopController" enabled="true">
          <boolProp name="LoopController.continue_forever">false</boolProp>
          <intProp name="LoopController.loops">-1</intProp>
        </elementProp>
        <stringProp name="ThreadGroup.num_threads">${{__P(threads,100)}}</stringProp>
        <stringProp name="ThreadGroup.ramp_time">${{__P(ramp,10)}}</stringProp>
        <boolProp name="ThreadGroup.scheduler">true</boolProp>
        <stringProp name="ThreadGroup.duration">${{__P(duration,180)}}</stringProp>
        <stringProp name="ThreadGroup.delay">0</stringProp>
      </ThreadGroup>
      <hashTree>
        <CSVDataSet guiclass="TestBeanGUI" testclass="CSVDataSet" testname="requests" enabled="true">
          <stringProp name="filename">perf/jmeter/ai_requests.tsv</stringProp>
          <stringProp name="fileEncoding">UTF-8</stringProp>
          <stringProp name="variableNames">TEXT,CHECK_IN</stringProp>
          <stringProp name="delimiter">\\t</stringProp>
          <boolProp name="quotedData">false</boolProp>
          <boolProp name="recycle">true</boolProp>
          <boolProp name="stopThread">false</boolProp>
          <stringProp name="shareMode">shareMode.all</stringProp>
        </CSVDataSet>
        <hashTree/>
        <JSR223Sampler guiclass="TestBeanGUI" testclass="JSR223Sampler" testname="recommendation ${{__P(MODE,B)}}" enabled="true">
          <stringProp name="scriptLanguage">groovy</stringProp>
          <stringProp name="cacheKey">true</stringProp>
          <stringProp name="script">{escape(GROOVY)}</stringProp>
        </JSR223Sampler>
        <hashTree/>
      </hashTree>
    </hashTree>
  </hashTree>
</jmeterTestPlan>
'''
    return head + login[start:end] + load


def main() -> None:
    rows = workload()
    (HERE / "jmeter" / "ai_requests.tsv").write_text("".join(f"{t}\t{c}\n" for t, c in rows))
    (HERE / "jmeter" / "ai_configs.jmx").write_text(plan())
    distinct = len({t for t, _ in rows})
    print(f"wrote {len(rows)} requests ({distinct} distinct texts) and perf/jmeter/ai_configs.jmx")


if __name__ == "__main__":
    main()
