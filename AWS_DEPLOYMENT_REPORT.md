# StayShare AWS deployment verification — December 5, 2026

The application was deployed and tested at **http://18.216.244.164** in AWS Ohio.
Repository: https://github.com/prags8585/StayShare. Deployment branch: `contract/aws-demo`.
Team review: https://github.com/prags8585/StayShare/pull/6. This branch has not been merged into shared main.
Application fix commit: `4a1e804`; the evidence/documentation commit follows it on the same branch.

## Actual infrastructure

- Account 243396654546, role AccountFullAccessRole, region us-east-2.
- EC2 `i-0a883dbda9a7dbb4d`, Ubuntu 24.04, m7i-flex.large (2 vCPU / 8 GiB), 4 GiB swap.
- Encrypted 80 GiB gp3 root disk, existing default VPC/public subnet.
- Security group `sg-027d585fea340d53e`: HTTP 80 public; SSH 22 only from owner IP 73.63.183.60/32.
- Launch template `lt-0d121ad483d0db755`, version 2; key `stayshare-demo-20261205`.
- Only production frontend port 80 is published. MySQL, MongoDB, Redis, Kafka, APIs and Ollama ports are private.
- 22 long-running containers and one completed topic initializer. No load balancer, EKS, ECS or managed databases.
- Six-hour automatic stop was scheduled at launch: approximately **9:27 PM Pacific December 5**.
  EBS persists and still incurs storage charges when stopped. Restarting changes the auto-assigned public IP.

The planned m7i.xlarge was rejected by the account's free-plan restriction. The deployment uses the permitted
m7i-flex.large without upgrading the account. The pre-launch balance was $55.91; this is not a current bill estimate.

## Verified behavior and evidence

Evidence is under `evidence/aws/2026-12-05/`; raw JMeter HTML reports also remain in ignored `deploy/aws/results/`.

| Area | Actual result |
|---|---|
| Frontend | Public HTTP 200; owner confirmed Brave loads it; automated guest login, destinations, search, property details, trip and AI UI inspected |
| Production routing | SPA/property detail refresh, same-origin API and notification WS worked; HTTP UUID fallback exercised |
| Identity | Host/guest signup, login, role protection and profile reads passed |
| Listings | Create/read/update/delete, MySQL/Mongo search, save/unsave passed |
| Flexible dates | Both backends returned an alternative date window around a held booking |
| Cache | MISS then HIT; listing update returned the new price; separate TTL=0/120 JMeter runs passed |
| Bookings | Request → PENDING, approval, decline, cancellation and overlap conflict passed |
| Race prevention | Five competing requests produced exactly one pending reservation; it was then cancelled |
| Recovery | Request remained PROCESSING with worker stopped, became PENDING after restart; replay retained its ID |
| Kafka | 29 topics × 3 partitions, replication 1; actual producer metadata and CLI-consumed booking.pending saved |
| Live updates | booking.pending received over the public notification WebSocket |
| Messaging/reviews | Message send/list, completed-stay review creation and host response passed |
| Analytics | Guest, host and platform dashboard endpoints passed; host inspection includes events and consumer lag |
| AI | Public task/result APIs, streamed opinions/results, approve/edit/reject passed in documented fallback mode |
| Process health | All 22 long-running containers healthy; one-shot initializer exited 0; no repeated crash restarts |
| Repeat seeding | Corrected guard skips populated data; no data reset on repeat |
| CI | Frontend build, lint/unit tests and complete developer Docker smoke test passed on 4a1e804 |

The initial verification was interrupted while initialization was still in progress. Final evidence uses the
completed rerun. A real seed-guard metadata-lock bug was corrected by releasing its read transaction before the
loader initializes tables; three regression cases now cover empty/full/partial databases. Native browser prompt
automation was intermittent; the browser-created pending booking was cancelled through the public API, and its
final state is recorded. Browser access later became unavailable; saved screenshots predate the final backup.

## Measured performance

All tests originated on the laptop and targeted the public Ohio IP. Login setup is excluded from the figures.

| Scenario | Samples | Threads | Mean ms | p95 ms | Requests/s | Errors |
|---|---:|---:|---:|---:|---:|---:|
| MySQL search, initial cache-on | 20 | 2 | 179.65 | 184 | 7.463 | 0% |
| Mongo search | 20 | 2 | 182.25 | 199 | 7.388 | 0% |
| Booking HTTP acknowledgement | 6 | 2 | 232.50 | 485 | 3.876 | 0% |
| AI Kafka workflow, fallback | 1 | 1 | 32402 | 32402 | 0.031 | 0% |
| MySQL search, cache off | 20 | 2 | 187.80 | 202 | 7.283 | 0% |
| MySQL search, cache restored | 20 | 2 | 185.45 | 186 | 7.218 | 0% |

These short runs demonstrate correct remote execution, not maximum capacity or statistically strong cache speedups.
Booking timings measure HTTP acceptance; asynchronous completion was separately verified. AI timing includes the
bounded debate/explanation workflow and fallback, not LLM inference. Some runs show the explainer missing its
bounded deadline and the chair supplying the final template; human decision paths still completed. Both complete
and bounded fallback outcomes remain in the evidence rather than being relabeled as model success.

## Operations and presentation

SSH key is private at `deploy/aws/runtime/stayshare-demo` on the owner's laptop; never commit it.
Private login password file: `deploy/aws/runtime/demo-password`; seeded users are `guest1@stayshare.dev` and
`host1@stayshare.dev` with their corresponding guest/host role. Production never uses the development password.

SSH: `ssh -i deploy/aws/runtime/stayshare-demo -o UserKnownHostsFile=deploy/aws/runtime/known_hosts ubuntu@18.216.244.164`
Then `cd ~/stayshare` and use:

```bash
sudo bash deploy/aws/manage.sh start
sudo bash deploy/aws/manage.sh stop
sudo bash deploy/aws/manage.sh restart
sudo bash deploy/aws/manage.sh status
sudo bash deploy/aws/manage.sh logs booking-worker
sudo bash deploy/aws/manage.sh topics
sudo bash deploy/aws/manage.sh lag
sudo bash deploy/aws/manage.sh seed
sudo bash deploy/aws/inspect.sh
```

For a short recovery demonstration use `sudo docker stop stayshare-aws-booking-worker-1`, submit one request,
then `sudo docker start stayshare-aws-booking-worker-1`. Compose `start booking-worker` also reruns the topic
initializer and can exceed 45 seconds; direct container start resumes the already-initialized deployment promptly.

AWS stop: `aws ec2 stop-instances --profile data260 --region us-east-2 --instance-ids i-0a883dbda9a7dbb4d`.
AWS start: `aws ec2 start-instances --profile data260 --region us-east-2 --instance-ids i-0a883dbda9a7dbb4d`.
Get its new IP with `aws ec2 describe-instances --profile data260 --region us-east-2 --instance-ids i-0a883dbda9a7dbb4d`.
The automatic stop applies to this first boot; schedule another bounded stop after a later restart.

See AWS_DEMO_GUIDE.md for Kafka publish/consume, exact JMeter commands, backups and cleanup, and
AWS_TROUBLESHOOTING.md for operational fixes. HTML graphs can be regenerated from any saved JTL using:
`jmeter -g samples.jtl -o report` (choose a new output directory).

Presentation explanation: “Our React app reaches eight services through Nginx on one AWS EC2 server. Kafka
connects the booking workers, notifications and six agents. MySQL keeps transactional booking data; MongoDB
stores flexible documents, and Redis caches reads. We tested the public AWS URL with JMeter and checked the
Kafka events and logs on the server.”

Cold backup completed successfully and the stack returned to 22 healthy containers. The full public API
verification passed again afterward. A private off-host copy is retained at
`deploy/aws/runtime/private-cloud-backup.tgz` (excluded from Git). Post-backup health and feature proof are
in the evidence directory.

## Limits

This is a single-host HTTP student demo. There is no domain/TLS certificate or high availability. Database/broker
ports are private, but use only synthetic demo data over HTTP. Ollama is deliberately not enabled on the restricted
8 GiB server; regex/template fallbacks are disclosed. Some UI interactions were verified by API rather than
exhaustive browser testing. This deployment evidence is not a guarantee of a grade or a course-wide code audit.

## Changed files and executed commands

The complete preparation file list and grouped command record are in AWS_PREPARATION_REPORT.md. The follow-up
changes are the seed-lock correction, production LoginPage hint, three seed regression cases, CI coverage for
those cases, this report, the updated guide and the sanitized AWS evidence directory.

Deployment commands: AWS STS identity; EC2 VPC/subnet/routes/instance/type/offering discovery; Canonical AMI SSM
lookup; current-IP lookup; local ssh-keygen; ec2 import-key-pair/create-security-group/authorize-security-group-ingress;
create-launch-template/create-launch-template-version/run-instances/describe-instances; Git stage/commit/push and
PR creation/checks; SSH uname/free/df, swap creation and fstab entry, clone/pull, bootstrap-ubuntu.sh, env.py,
manage.sh start/seed/status, inspect.sh, Docker logs/stats and one root KILL of the seeder's own blocking session.
The unsupported --min-count/--max-count attempt and disallowed m7i.xlarge launch failed without creating instances.

Verification commands: validate_public.py; private operator scripts for extended features, recovery, AI stream
and cache comparison; six jmeter_aws.py runs with explicit public URL, private password file, bounded threads/loops;
actual shared Kafka publisher and kafka-console-consumer; SCP of private credentials and operational evidence;
Apache JMeter download + SHA512 verification + Java 17 version check; browser login/search/property/trip/AI actions;
make lint; 16 deployment/seed tests; production frontend rebuild; repeat guarded seed; cold backup.
Raw provisioning action arguments/results are retained privately in deploy/aws/runtime/deployment-actions.jsonl.
Private keys/passwords, OAuth data and raw JWTs are intentionally excluded from the public command record.
