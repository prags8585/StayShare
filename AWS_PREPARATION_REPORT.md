# Historical AWS preparation handoff

This records the preparation stage. Deployment was subsequently authorized and completed.
See `AWS_DEPLOYMENT_REPORT.md` for current resources and actual AWS test results.

Date: 2026-12-05. Branch: `contract/aws-demo`, based on remote main `7f2ebc9`.
Previous flexible-date PR #5 was already merged; the latest destination-map/UI work is preserved.

## Deployment status

**Not deployed. No public StayShare AWS URL exists yet. No AWS load test has run.**
The owner requested a read-only AWS access/credit check before resource changes.
AWS sign-in through the Brave extension and `aws login --profile data260 --region us-east-2` succeeded.
STS returned account `243396654546` / `AccountFullAccessRole`. Refreshed AWS Settings showed **$55.91** remaining
credits and the free-plan end date February 27, 2027. EC2 query returned no active or stopped instances in Ohio.
No instance, key pair, security group, public IP, volume or other AWS resource was created during preparation.

To deploy next: confirm starting a dedicated EC2 demo in Ohio, choose the supported instance/size and spending
window, and establish a matching SSH key or SSM access. Proposed baseline: Ubuntu 24.04 x86_64, m7i.xlarge,
80 GiB encrypted gp3, SSH only from the owner's current IP, public HTTP, all data services private.
Check current pricing and free-plan restrictions before launch. No plan upgrade or new AWS account is needed.

## Inspected architecture

Read README, main contract, developer Compose, env template, Makefile, gateway, frontend packages/API/WS,
all eight service Dockerfiles, topic initializer, seed loader, JMeter plans/generator/harness, CI,
shared Kafka/auth/database/configuration code and existing test fixtures.

There are eight APIs, two workers and six separate AI agents; MySQL, MongoDB, Redis, Kafka (29 application
topics, 3 partitions) and optional Ollama. The old frontend was Vite-only, DB/service ports were published,
MySQL/JWT demo secrets were fixed, and Kafka's host listener advertised localhost. The production stack replaces
those deployment assumptions while keeping the existing development stack and application contracts.
No service logic or historical evidence was removed.

## Verification actually performed

| Check | Result |
|---|---|
| Existing make test suite with local socket permission | 216 passed, 176 skipped, no failures |
| Skips | DB-backed integration tests plus one optional WS scenario; full local DB stack was not started |
| Lint | Passed after fixing a pre-existing seed-loader long line and new-file import ordering |
| Frontend npm ci and production build | Passed on current remote-main lockfile |
| HTTP UUID fallback | 1,000 unique correctly formatted UUIDv4 IDs passed |
| Production Compose config and 13 AWS config checks | Passed; DB/API/broker ports private, debug false, internal Kafka listener |
| Disposable Nginx proxy checks | 9 passed: SPA refresh, POST body forwarding, notification/AI WS upgrades |
| Shell syntax / Python syntax / XML plans / diff whitespace | Passed |
| Complete production image build and all-container health | Not run; laptop free space reached approximately 1.7 GiB |
| AWS application feature/browser checks | Not run: no instance/public URL |
| AWS JMeter results | Not run: no deployment; JMeter CLI also not installed locally |

Docker Desktop was started for isolated proxy checks. Temporary proxy-test containers and their network were
removed automatically; no user Docker volumes/images were deleted. An official nginx:1.27-alpine image was pulled.
Npm reports two dependency advisories; versions were preserved rather than applying a breaking forced update.
The production frontend is static Nginx, not the Vite development server.

## Files changed or added

- `.dockerignore`: exclude private runtime settings/results from backend build contexts.
- `.gitignore`: ignore production runtime and test results.
- `.github/workflows/ci.yml`: add deployment-config and HTTP UUID regression checks.
- `README.md`: link production deployment instructions.
- `main.md`: scoped AWS contract addendum.
- `db/seed/load_seed.py`: formatting-only fix for a line already failing lint on main.
- `frontend/src/shared/api.ts`: secure-random UUID fallback for public HTTP.
- `frontend/Dockerfile`: multi-stage production build/static Nginx serving.
- `frontend/.dockerignore`: exclude development artifacts from frontend build.
- `frontend/nginx.production.conf`: same-origin API/WS forwarding and SPA refresh handling.
- `frontend/tests/new-id.mjs`: HTTP UUID regression check.
- `deploy/aws/compose.yaml`: standalone production services, private ports, secrets, health/restart/log settings.
- `deploy/aws/gateway.conf`: existing routes with query-free access logging.
- `deploy/aws/mongo-user.js`: initialize scoped application DB user.
- `deploy/aws/worker_health.py`: worker process and dependency checks.
- `deploy/aws/env.py`: create private randomized settings once.
- `deploy/aws/seed_once.py`: guard destructive development seeder and suppress credential output.
- `deploy/aws/dc.sh`: select the production configuration explicitly.
- `deploy/aws/manage.sh`: repeatable lifecycle, seeding, logs/topics/lag commands.
- `deploy/aws/bootstrap-ubuntu.sh`: official Docker Engine installation for Ubuntu 24.04.
- `deploy/aws/backup.sh`: cold-volume backup with automatic restart.
- `deploy/aws/inspect.sh`: health, seed counts, restarts, topics, lag and resource usage.
- `deploy/aws/validate_public.py`: bounded public-API feature verification with saved evidence.
- `deploy/aws/jmeter_aws.py`: public-target JMeter runner with bounded loads and saved reports.
- `deploy/aws/proxy_probe.py`: disposable local routing-test backend, excluded from production services.
- `perf/jmeter/search_cache.jmx`: configurable protocol/password/timeouts.
- `perf/jmeter/booking_request.jmx`: configurable protocol/password/timeouts.
- `perf/jmeter/ai_configs.jmx`: regenerated configurable protocol/password/timeouts and AI client origin.
- `perf/make_ai_plan.py`: generator kept in sync with generated plan.
- `tests/e2e/test_aws_config.py`: offline production isolation/targeting regression tests.
- `tests/e2e/test_aws_proxy.py`: opt-in disposable container proxy regression tests.
- `AWS_DEMO_GUIDE.md`: complete deployment, feature, Kafka, logs, JMeter, backup and explanation guide.
- `AWS_TROUBLESHOOTING.md`: symptom-specific operational fixes.
- `AWS_PREPARATION_REPORT.md`: this status/change/command record.

## Command record

Commands are grouped by purpose; repeated reads/polls are consolidated. Credentials, login authorization URLs,
temporary OAuth callback data and generated secret values are intentionally excluded.

Repository/source inspection:
```bash
pwd
git status --short --branch
git remote -v
git log -4 --oneline
git ls-remote origin HEAD
gh pr view 5 --json state,mergedAt,baseRefName
git fetch origin main
git switch -c contract/aws-demo origin/main
rg --files -g AGENTS.md -g '*Dockerfile*' -g '*.jmx' -g '*.yml' -g '*.yaml' -g '*seed*' -g '*topic*'
cat README.md main.md Makefile .env.example docker-compose.yml gateway/nginx.conf frontend/package.json
cat .github/workflows/ci.yml services/*/Dockerfile .gitignore .dockerignore requirements-dev.txt
cat shared/stayshare_common/config.py shared/stayshare_common/app.py
cat frontend/src/shared/api.ts frontend/src/shared/ws.ts frontend/src/main.tsx frontend/vite.config.ts
cat perf/jmeter/search_cache.jmx perf/jmeter/booking_request.jmx perf/jmeter/ai_configs.jmx
cat perf/run.sh perf/run_experiments.py perf/make_ai_plan.py db/seed/load_seed.py infra/kafka/create_topics.sh
# Focused sed/rg reads also inspected user/property/messaging/review/AI schemas, routes and DAL,
# property test fixtures, booking e2e helpers, AI Ollama fallback and model client.
command -v aws
command -v docker
command -v jmeter
df -h .
du -sh frontend/node_modules .venv
```

Account access (all cloud operations read-only except refreshing the local login session):
```bash
aws --version
aws configure list-profiles
aws configure get region --profile data260
aws configure get region --profile data260-school
aws sts get-caller-identity --profile data260 --query '{Account:Account,Arn:Arn}' --output json
aws sts get-caller-identity --profile data260 --region us-east-2 --query '{Account:Account,Arn:Arn}' --output json
aws login --profile data260 --region us-east-2 --no-browser # rejected by this CLI: unsupported option
aws login help
aws login --profile data260 --region us-east-2
aws ec2 describe-instances --profile data260 --region us-east-2 \
  --filters Name=instance-state-name,Values=pending,running,stopping,stopped \
  --query 'Reservations[].Instances[].{ID:InstanceId,State:State.Name,Type:InstanceType,IP:PublicIpAddress,Name:Tags[?Key==`Name`]|[0].Value}' --output json
```

Brave actions: selected the connected extension browser (confirmed Brave), claimed the existing AWS Settings
projects tab, refreshed its displayed credits, opened the newly generated CLI authorization URL in Brave,
selected the existing Fresh Canvas session, and completed the normal callback. No passwords/session stores read.

Local validation/preparation:
```bash
make lint
make test # first run hit sandbox socket restriction; rerun with local socket permission passed
npm ci --cache /private/tmp/stayshare-npm-aws # frontend working directory
npm run build # frontend working directory
open -a Docker
docker compose version
docker info --format '{{.ServerVersion}}'
docker image ls --format '{{.Repository}}:{{.Tag}} {{.Size}}'
docker pull nginx:1.27-alpine
docker image inspect nginx:1.27-alpine --format '{{.Id}}'
ps -Ao pid,comm # filtered to Docker credential helper/process names during a slow pull
.venv/bin/python perf/make_ai_plan.py
python3 deploy/aws/env.py
bash deploy/aws/dc.sh config --quiet
.venv/bin/python -m ruff check deploy/aws --select I --fix
.venv/bin/python -m ruff check deploy/aws tests/e2e/test_aws_config.py tests/e2e/test_aws_proxy.py
.venv/bin/python -m pytest tests/e2e/test_aws_config.py -q
.venv/bin/python -m pytest --collect-only -q tests/e2e/test_aws_config.py
RUN_AWS_PROXY_TESTS=1 .venv/bin/python -m pytest tests/e2e/test_aws_proxy.py -q
node frontend/tests/new-id.mjs
bash -n deploy/aws/*.sh
python3 -m compileall -q deploy/aws
python3 deploy/aws/jmeter_aws.py --help
.venv/bin/python deploy/aws/validate_public.py --help
git diff --check
git diff --stat
git diff --numstat
```

The proxy fixture additionally runs `docker network create`, two disposable `docker run` containers (Python
probe backend and official Nginx serving the built frontend), `docker port`, then removes those exact containers
and network in its finally block. Config tests run `docker compose config --format json` with synthetic secrets.
No production `start`, `seed`, backup, AWS public validator or JMeter workload command has been executed.

## Demo commands and explanation

See `AWS_DEMO_GUIDE.md` for the exact production start/stop/restart/log/Kafka/seed/JMeter commands, optional
Ollama setup, manual EC2 launch/security group/SSH steps, performance result placeholders and professor script.
The complete feature list is a checklist of pending AWS demonstrations, not a claim those features have already
passed on EC2. Historical evidence remains intact.
