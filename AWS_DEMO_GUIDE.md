# StayShare AWS professor demo

## Current verified state

Preparation date: 2026-12-05. Source baseline: `7f2ebc90df7b005c89a5ece0ac5cd9e5fa644ec5`.
AWS account `243396654546`, profile `data260`, region **us-east-2 (Ohio)**, project Fresh Canvas.
CLI identity verified as `AccountFullAccessRole`. AWS Settings displayed **$55.91** credits when refreshed.
EC2 inventory returned no pending, running, stopping or stopped instances in Ohio.
**No AWS instance has been created and no AWS application URL or AWS performance result is claimed.**
The owner's latest instruction keeps cloud operations read-only until deployment is explicitly confirmed.
Do not confuse previous localhost results in `perf/results/` with AWS evidence.

Public application URL after launch: **`http://<EC2_PUBLIC_IP>`** (replace with the verified address).

## Architecture and resources

```mermaid
flowchart TD
  B[Guest and host browsers] -->|HTTP 80 or optional HTTPS 443| F[Production Nginx + built React]
  F --> G[Private Nginx API gateway 8080]
  G --> S[8 FastAPI services]
  S --> K[Private Kafka: 29 topics / 3 partitions / replication 1]
  K --> W[Booking worker + analytics worker + 6 independent AI agents]
  W --> K
  K --> N[Notification service and AI stream]
  N -->|WebSocket via gateway and frontend| B
  S --> D[Private MySQL / MongoDB / Redis]
  W --> D
  W -. optional .-> O[Private Ollama]
```

Proposed resources: one EC2 Ubuntu 24.04 x86_64 host, one encrypted gp3 root volume (80 GiB),
one dedicated security group, the existing VPC/public subnet, and one public IPv4 address.
No EKS, ECS, NAT gateway, RDS, MSK, or load balancer is required. Named Docker volumes persist the databases
and Kafka on EBS. This is a single-host student demo, not a highly available deployment.

Sizing: start with **m7i.xlarge (4 vCPU, 16 GiB)** for the entire stack using the documented AI fallback.
CPU Ollama alongside all databases may need 32 GiB and still have substantial latency; enable only after measuring.
Check regional availability, free-plan restrictions, current hourly price, EBS, and IPv4 cost before launch.
Avoid burst-credit surprises from sustained JMeter runs on T-family instances.

## Access and EC2 launch (after cost approval)

On the laptop:

```bash
aws sts get-caller-identity --profile data260 --region us-east-2
aws ec2 describe-instance-type-offerings --profile data260 --region us-east-2 \
  --location-type region --filters Name=instance-type,Values=m7i.xlarge
aws ec2 describe-vpcs --profile data260 --region us-east-2 \
  --filters Name=is-default,Values=true --query 'Vpcs[].VpcId'
aws ec2 describe-key-pairs --profile data260 --region us-east-2 --query 'KeyPairs[].KeyName'
```

Use the EC2 console in **Ohio**: launch a dedicated instance with the current Canonical Ubuntu Server 24.04 LTS
x86_64 AMI, the size above, encrypted gp3 storage, and IMDSv2 required (hop limit 2).
Use an existing public subnet with an Internet Gateway route and assign a public IPv4 address.
Tag the instance, volume, and security group `Project=StayShareDemo` and `Owner=Vedant`.
Choose an existing key pair only if you possess its matching private key; otherwise create a demo key pair and
save the private key securely. Never put account credentials or app secrets in EC2 user data.

Inbound security group rules: **TCP 22 from your current public IPv4 /32 only**, TCP 80 from `0.0.0.0/0`,
and TCP 443 from `0.0.0.0/0` only once HTTPS is configured. No DB, Kafka, Ollama, Kafka UI, 8080 or 8001-8008 rules.
Outbound HTTPS/DNS and container image downloads must work. Review every attached security group: rules combine.
Docker publishes only frontend HTTP; Kafka UI is an optional loopback-only diagnostic tool.

```bash
chmod 400 /path/to/stayshare-demo.pem
ssh -i /path/to/stayshare-demo.pem ubuntu@<EC2_PUBLIC_IP>
```

## Repository and installation

Clone the reviewed `contract/aws-demo` branch once it is pushed/reviewed, or transfer the prepared checkout using
`rsync` over SSH. Do not upload `.env`, `.venv`, `node_modules`, `deploy/aws/runtime` or previous private results.
Never put a GitHub token in a clone URL or shell history. Use existing GitHub SSH access for a private repo.

```bash
git clone --branch contract/aws-demo https://github.com/prags8585/airbnb-project.git
cd airbnb-project
bash deploy/aws/bootstrap-ubuntu.sh
sudo python3 deploy/aws/env.py
sudo bash deploy/aws/manage.sh start
sudo bash deploy/aws/manage.sh seed
sudo bash deploy/aws/inspect.sh
```

`start` builds the frontend and API images, waits for DB health, and automatically creates all Kafka topics.
It is safe to rerun. `seed` refuses a partially populated DB and skips an already populated DB. It invokes the
existing deterministic seed only on an empty database. Do not run the developer `make seed` against demo volumes:
that command replaces data. Named production volumes are separate from the developer Compose project.

Private configuration: `deploy/aws/runtime/.env`, created once with mode 600 and never committed or printed by
the wrapper. Keep a protected backup. Defaults are generated independent secrets for JWT, MySQL, MongoDB, Redis
and seeded demo-account passwords. All users in the seed use `DEMO_PASSWORD`, not the published development password.
Retrieve that value privately for typing into the browser; do not display it during screen sharing.

| Variable | Purpose |
|---|---|
| `JWT_SECRET` | Generated signing secret; changing it logs everyone out |
| `MYSQL_PASSWORD`, `MYSQL_ROOT_PASSWORD` | Generated separate DB credentials |
| `MONGO_PASSWORD`, `MONGO_ROOT_PASSWORD` | App readWrite user and separate administrator |
| `REDIS_PASSWORD` | Private cache authentication |
| `DEMO_PASSWORD` | Random password applied during first seeding |
| `HTTP_BIND`, `HTTP_PORT` | Public frontend bind, default 0.0.0.0:80 |
| `OLLAMA_URL`, `OLLAMA_MODEL` | Private model endpoint and default model |
| `AI_SMALL_MODEL`, `AI_FRONTIER_MODEL` | Model routing choices |
| `LLM_TIMEOUT_S` | 8-second timeout default for fallback demo |
| `SEARCH_CACHE_TTL_S`, `PROPERTY_CACHE_TTL_S` | 120/600 seconds; both 0 disables caching |

`DEBUG_FAULTS=false` is enforced in the production Compose file; no debug failure injection is exposed.
Internal DB URLs and `KAFKA_BOOTSTRAP=kafka:9092` are assembled from the private configuration.
Changing DB passwords in the file does **not** rotate users in existing volumes; rotate inside the DB first.
Secrets Manager/SSM is optional; using either requires a scoped instance role and a separate retrieval step.

## AI and Ollama

All six agents remain enabled. Matcher, risk, fairness, and chair decisions are deterministic Python.
Parser and explainer try Ollama; existing regex/template fallbacks take over on connection errors/timeouts.
The default optional Ollama container is not started; `http://ollama:11434` fails promptly and the language tasks
record fallback outcomes. This is an **AI workflow demo with deterministic language fallback**, not evidence of
real model inference. State the mode clearly. No model API should be publicly exposed.

For real model inference, enable the existing optional CPU Ollama service on a sufficiently sized instance:

```bash
sudo bash deploy/aws/dc.sh --profile llm up -d ollama
sudo bash deploy/aws/dc.sh exec -T ollama ollama pull llama3.2:3b
# Only if the larger model is needed and there is enough RAM/storage:
sudo bash deploy/aws/dc.sh exec -T ollama ollama pull llama3.1:8b
```

Increase `LLM_TIMEOUT_S` after measuring CPU latency and recreate the API/agents using `manage.sh start`.
The explainer has its own 30-second chair deadline: a slower call may yield a template even when Ollama is running.
Start with a single small model for ordinary requests; explicitly test each routed model before claiming routing works.
For a short demo, the fallback costs no model inference charge. A CPU small-model trial is the next step; avoid
leaving a GPU running. Switching to a hosted model would need an explicit adapter, credentials, and new validation.

## Feature verification and demo checklist

On a load-generator machine with the repository virtual environment:

```bash
.venv/bin/python deploy/aws/validate_public.py --url http://<EC2_PUBLIC_IP>
```

The verifier creates its own demo host/guest/listings, tests signup/login, both search strategies, details,
booking pending/approve/decline/cancel, conflicting requests, a 5-request race, notification delivery through
Kafka and WebSocket, messaging, review listing, dashboards, and the AI result/approval flow. It retains records
for the trace explorer and cancels successful test bookings. A failed run writes partial status evidence.
It does **not** claim to prove review creation, seed counts, all browser interactions, or process health.

- [ ] Load public homepage and refresh `/properties/<id>` / `/messages` without a 404.
- [ ] Guest signup/login/profile; host signup/login and host listing create/edit/availability.
- [ ] Search filters, Exact/±1/±2/±3 dates, MySQL/Mongo results, save/unsave and destination map.
- [ ] Show `X-Cache` MISS then HIT; update a property and verify new data and invalidation.
- [ ] Booking flow in guest and host browsers: PROCESSING → PENDING → CONFIRMED; decline and cancellation.
- [ ] Five simultaneous requests produce exactly one taken booking; inspect corresponding traces.
- [ ] Second guest sees availability change; host/guest messages arrive without refresh.
- [ ] Login as a seeded guest with a COMPLETED reservation that has no review, create a review and host reply.
- [ ] Guest/host/platform/AI dashboards, consumer lag and trace explorer show real deployment data.
- [ ] Submit AI request, watch all debate stages, inspect parser source, approve/edit/reject.
- [ ] Inspect all service health, seed counts, restart counts, logs, and Kafka groups on EC2.
- [ ] With a fresh request queued, briefly stop/start booking-worker and show the result appears once.
- [ ] Finish by stopping EC2 after preserving required evidence and backups.

## Kafka inspection and publishing/consuming

Run on EC2 from the repository. No public Kafka listener is needed.

```bash
sudo bash deploy/aws/manage.sh topics
sudo bash deploy/aws/dc.sh exec -T kafka /opt/kafka/bin/kafka-topics.sh \
  --bootstrap-server kafka:9092 --describe --topic booking.requested
sudo bash deploy/aws/manage.sh lag
# Run before requesting a booking in the public UI; Ctrl+C after observing events.
sudo bash deploy/aws/dc.sh exec -T kafka /opt/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server kafka:9092 --topic booking.requested --from-beginning --max-messages 1 --timeout-ms 30000
sudo bash deploy/aws/dc.sh exec -T kafka /opt/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server kafka:9092 --topic booking.pending --from-beginning --max-messages 1 --timeout-ms 30000
# Publish a valid read-only analytics event using the shared producer and existing envelope sample:
sudo bash deploy/aws/dc.sh run --rm --no-deps -v "$PWD/scripts:/repo/scripts:ro" \
  analytics-service python /repo/scripts/publish_event.py --topic property.viewed
# Observe it with the Kafka CLI (raw JSON publishing must follow the envelope contract):
sudo bash deploy/aws/dc.sh exec -T kafka /opt/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server kafka:9092 --topic property.viewed --from-beginning --max-messages 1 --timeout-ms 30000
```

For a raw publishing-command demonstration, copy a **complete valid envelope** from the producer output into
`deploy/aws/runtime/event.json`, set fresh UUID event/trace IDs and matching `event_type`, then:

```bash
sudo bash deploy/aws/dc.sh exec -T kafka /opt/kafka/bin/kafka-console-producer.sh \
  --bootstrap-server kafka:9092 --topic property.viewed < deploy/aws/runtime/event.json
```

The booking API produces `booking.requested`, keyed by property ID. The booking worker consumes it, locks the
property in MySQL, stores its decision plus duplicate record, publishes `booking.pending`/`booking.rejected`,
then commits the input offset. Notification consumers push to the proper WebSocket users/property channels.
AI agents communicate only via their Kafka topics; the chair gathers rankings, challenges, votes, and explanation.
Ordering is within one partition of one topic, not across all topics. Retention is 24 hours or the configured
per-partition byte limit; uncommitted offsets do not override retention. Broker replication is 1 on this single host.

## Logs and repeat-demo health

```bash
sudo bash deploy/aws/manage.sh logs booking-worker
sudo bash deploy/aws/manage.sh logs notification-service
sudo bash deploy/aws/manage.sh logs ai-chair
sudo bash deploy/aws/dc.sh logs --since 10m --tail 200 gateway frontend
sudo bash deploy/aws/inspect.sh
sudo bash deploy/aws/dc.sh exec -T kafka /opt/kafka/bin/kafka-consumer-groups.sh \
  --bootstrap-server kafka:9092 --group booking-worker --describe
```

Log rotation is capped at 3 × 10 MB per container. Nginx logs omit query strings because WS authentication
uses query tokens. API health is process liveness; worker health is PID/dependency reachability. Neither alone proves
consumer progress: show lag and a fresh end-to-end request. Docker restart policies restart exited containers;
they do not automatically restart a merely unhealthy process. Compare restart counts twice between rehearsals.

## JMeter against AWS

Use Apache JMeter 5.6.3 with Java 17+ on the laptop or a separate load generator. Keep it off the app host
when measuring user-facing network performance. Existing plans accept `host`, `port`, `protocol`, and `password`.
The AWS runner requires an explicit public URL, bounds the load, creates a private temporary properties file,
and saves CSV JTL, logs, a JMeter HTML report/graphs, a sanitized command/settings record, and per-label summary.
It removes the temporary credential file after completion. Treat raw results as private demo evidence.

Copy only the production `DEMO_PASSWORD` into a private password file on the load-generator machine (mode 600).
Never put the password in screenshots, command arguments or Git. The EC2 security group does not change.

```bash
python3 deploy/aws/jmeter_aws.py --url http://<EC2_PUBLIC_IP> \
  --scenario search-mysql --threads 2 --loops 5 --password-file /private/path/demo-password
python3 deploy/aws/jmeter_aws.py --url http://<EC2_PUBLIC_IP> \
  --scenario search-mongo --threads 2 --loops 5 --password-file /private/path/demo-password
python3 deploy/aws/jmeter_aws.py --url http://<EC2_PUBLIC_IP> \
  --scenario booking --property <FRESH_JMETER_PROPERTY_ID> --threads 2 --loops 3 \
  --password-file /private/path/demo-password
python3 deploy/aws/jmeter_aws.py --url http://<EC2_PUBLIC_IP> \
  --scenario ai --threads 1 --duration 15 --password-file /private/path/demo-password
```

`validate_public.py` returns a fresh listing ID for JMeter. Create another new listing before each booking test:
the original booking plan assigns date slots starting from the same offset on every run. A repeat on the same
listing intentionally conflicts. Booking JMeter measures the HTTP 202 acknowledgement, not the eventual decision;
check worker lag, reservation counts and traces afterward. AI uses the actual Kafka workflow (`KR`) and polls
for the result. In fallback mode label these timings **fallback**, not LLM performance.

For cache comparison, record the baseline then set both cache TTLs to 0 in the private EC2 environment,
run `sudo bash deploy/aws/manage.sh start`, and repeat the same search workload. Restore 120/600 and recreate
the service afterward. Record `X-Cache` separately using browser developer tools or a scripted API probe.
Do not stop Redis to manufacture a normal cache-off result; that is a separate failure scenario.

| AWS scenario | requests | throughput | average | p95 | errors | status |
|---|---|---|---|---|---|---|
| MySQL search, cache on/off | — | — | — | — | — | Not run; no AWS deployment |
| Mongo search | — | — | — | — | — | Not run |
| Booking acknowledgement + event checks | — | — | — | — | — | Not run |
| AI Kafka workflow (record model/fallback mode) | — | — | — | — | — | Not run |

Interpret results per label, excluding setup login when discussing search/booking performance. Report the load,
test duration, EC2 size, network path, cache state, and mode. A small run proves demo stability, not capacity.
Do not reuse previous laptop performance figures as AWS results.

## Backup, shutdown and cleanup

```bash
sudo bash deploy/aws/backup.sh /home/ubuntu/stayshare-backup
sudo bash deploy/aws/manage.sh stop
aws ec2 stop-instances --profile data260 --region us-east-2 --instance-ids <INSTANCE_ID>
# Later: restart the same EC2 instance, obtain its new IP if not using an Elastic IP, then:
sudo bash deploy/aws/manage.sh restart
```

The backup briefly stops the stack and copies all named volumes plus its matching secrets; protect/copy it off-host.
To restore, use the same source commit and image versions, a stopped empty stack, the matching volume names and
secrets. Extract each archive into its matching volume before startup. Do not restore into a running or nonempty DB.
`manage.sh down` removes containers/networks but retains volumes. Never run `down -v` on evidence you need.
Stopping EC2 stops compute charges but **EBS and retained public IPs/snapshots may still cost money**.
For zero retained demo resources, back up first, then explicitly terminate the tagged instance and confirm the
root volume deletion setting; remove only the demo's remaining volumes, snapshots, key pair, SG and Elastic IP.
No automated destructive cleanup is included. This does not touch the deleted LabPair infrastructure.

## Optional domain and HTTPS

HTTP works for the student demonstration, including the secure-random UUID fallback. It does not encrypt
passwords or tokens in transit. Use synthetic data only. For HTTPS, point a domain A record to the instance,
obtain a trusted certificate (for example via Certbot webroot), add a 443 listener/certificate mount to the
frontend Nginx configuration, publish 443, and open that port in the SG. Redirect 80 to 443 after validation.
The existing frontend automatically chooses `wss` on HTTPS; the API remains same-origin. Test browser navigation,
REST, and both WS paths again. HTTPS is not configured or claimed by this preparation.

## Short architecture explanation

“We run the complete application on one EC2 host using Docker Compose. Nginx serves React and routes API calls
to eight services. Kafka connects booking workers, notifications, and six recommendation agents. MySQL protects
booking transactions, MongoDB stores messages and agent state, and Redis caches searches. Only the web entry
point is public. We demonstrate the actual cloud deployment, its logs, event flow, and measured JMeter results.”

References: [Docker Ubuntu installation](https://docs.docker.com/engine/install/ubuntu/),
[EC2 security groups](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-security-groups.html),
[EC2 stop/start behavior](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/Stop_Start.html).
