# Teammate demo checklist — live AWS test

Target: **http://16.59.47.61**. The old address 18.216.244.164 is no longer this deployment's address.
The existing instance was stopped at the start of this request; it was restarted without creating new infrastructure.
A new three-hour automatic stop was scheduled. Instance: i-0a883dbda9a7dbb4d, region us-east-2.

**Result: 36 passed checks, no unresolved failed checks. No application code changes were needed.**
Evidence: `evidence/aws/checklist-862504ca/results.json`, direct SQL proof in the same file,
Kafka terminal output and infrastructure/agent logs under its `host/` directory. `verification.json` hashes the files.

| Requested item | Verified result |
|---|---|
| Create user and show DB | Created isolated guest and host; queried AWS MySQL directly and matched UUIDs, email, edited names/phone/location and hashed-password length |
| Login | Both newly created roles successfully logged in |
| Fill personal details | Guest name, phone, location and preferences persisted; host name and phone persisted |
| Round-trip property booking | Public API request → PROCESSING/PENDING → host CONFIRMED → guest CANCELLED; overlapping request rejected |
| All filters | City, keyword, capacity, min price, max price, price range, property type, all amenities and date availability checked against controlled expected IDs on MySQL and MongoDB |
| Sort and pagination | Price ascending/descending, minimum rating, rating sort and nonoverlapping pagination checked on both databases |
| Host/user booking analytics | Confirmed booking produced host revenue; guest dashboard counted the booking and cancellation; host showed four test listings |
| Booking history | Both guest and host histories contained the same cancelled reservation |
| Reviewing | Created a review for an unused completed seeded stay, saved a host reply and read both back |
| Multi-agent trace/logs | Fresh task reached AWAITING_APPROVAL; all three analysts produced rankings and votes; trace included parser/matcher/risk/fairness/chair/explainer; AWS agent logs retained; task then rejected to finish test |
| Duplicate same email | Guest and host duplicates, including uppercase input, returned the documented 422 UNPROCESSABLE email error |
| Editable fields | Guest and host edits verified by reads and SQL; property description/price edits verified by readback |
| Kafka topics in terminal | Executed `sudo bash deploy/aws/manage.sh topics` on AWS; output retained; full inspection includes partitions and consumer groups |

The first duplicate-email assertion incorrectly expected HTTP 409. The application correctly returned 422, as
specified in docs/api/users.md. Both role cases were rerun using that contract. Initial results are retained in
`initial-results.json`; this is a corrected test expectation, not an application fix or a hidden failure.

## Scope and demonstration limits

These fresh checks exercised the actual public AWS HTTP APIs, with read-only database/Kafka/log inspection over
SSH on the AWS host. They were not an exhaustive click-through of every browser widget. They establish backend
behavior for the listed demo actions; earlier browser screenshots remain separate evidence.

AI was tested in the disclosed regex/template fallback mode, not Ollama inference. The complete booking test used
future dates and was cancelled afterward; review testing used a separate legitimately completed seeded stay.
Test accounts/listings and review evidence were retained for traceability. No teammate accounts were modified.
All 22 long-running containers were healthy after testing. This is checklist evidence, not a guaranteed grade.

## Terminal commands for presenting

From the laptop checkout:

```bash
ssh -i deploy/aws/runtime/stayshare-demo -o UserKnownHostsFile=deploy/aws/runtime/known_hosts ubuntu@16.59.47.61
```

On AWS:

```bash
cd ~/stayshare
sudo bash deploy/aws/manage.sh topics
sudo bash deploy/aws/manage.sh lag
sudo bash deploy/aws/manage.sh logs booking-worker
sudo bash deploy/aws/manage.sh logs ai-chair
sudo bash deploy/aws/inspect.sh
sudo shutdown --show
```

The public IP changes after stop/start. Check the instance address before sharing a link again. The three-hour
shutdown limits this test window; cancel or reschedule it explicitly if a longer rehearsal is required.
