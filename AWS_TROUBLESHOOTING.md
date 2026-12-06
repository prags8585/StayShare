# StayShare AWS troubleshooting

Use the production wrapper from the repository root: `sudo bash deploy/aws/dc.sh ...`.
Do not fix connectivity by publishing internal database or broker ports.

| Symptom | Inspect | Action |
|---|---|---|
| Containers not starting | `dc.sh ps -a`, `dc.sh logs --tail 100 SERVICE`, `docker stats --no-stream` | Check memory/disk, missing generated environment and init/health failures. Run `manage.sh start` again after fixing the cause. |
| Docker socket permission denied | `sudo docker info` | Use sudo consistently, or explicitly grant docker-group access and reconnect. Membership is effectively host-root access. |
| Kafka connection errors | `dc.sh logs --tail 100 kafka`, `manage.sh topics`, `manage.sh lag` | Services must use `kafka:9092` inside the network. The broker must be healthy and topic initialization completed. |
| Wrong advertised listener | `dc.sh exec kafka env` (filter only Kafka listener variables) | Production advertises `PLAINTEXT://kafka:9092`; never the EC2 public IP or localhost. Recreate Kafka after configuration correction, preserving its volume. |
| DB connection/authentication errors | DB health and API logs; `inspect.sh` | Check users/passwords against existing volumes. `.env` changes do not rotate existing MySQL/Mongo users. Restore the original secrets or explicitly rotate DB credentials. |
| Mongo init fails | `dc.sh logs mongo` | Init scripts run only for a new volume. Existing volumes need an explicit app-user migration; don't delete data to rerun initialization. |
| Frontend is blank | Browser Console/Network, `dc.sh logs frontend`, `curl -I http://PUBLIC_IP/` | Confirm built assets exist, production frontend is running, and port 80 reaches it. No Vite server is needed. |
| Browser says randomUUID unavailable | Browser console | Confirm the deployment includes the `newId()` secure-random fallback. Public HTTP is not a secure browser context. |
| API receives HTML | Inspect request method/Accept header and frontend Nginx locations | HTML navigation gets index.html; REST calls must use JSON Accept. Preserve method, path and request body through both proxies. |
| Refreshing a property/messages URL fails | `curl -H 'Accept: text/html' http://PUBLIC_IP/properties/ID` | Confirm the production SPA navigation rule is active. |
| API returns 502/503 | `dc.sh ps`, API/gateway logs | Check internal DNS and service health; gateway is internal on 8080. Do not point the browser at service ports. |
| WebSocket fails | Browser Network → WS, frontend/gateway/notification logs | Both Nginx proxies must pass Upgrade/Connection headers. Use the public origin and ws/wss matching the webpage. Obtain a current JWT. |
| Live update missing after reconnect | Fetch the current REST state | Ordinary notification pushes aren't a durable inbox. AI debate history separately replays from MongoDB. |
| Ollama failure or slow response | `dc.sh --profile llm ps`, `dc.sh logs ai-parser ai-explainer`, model list | With no model use the documented fallback. With a model check the private URL, installed model name, RAM, and timeout. Never expose 11434 publicly. |
| AI request stalls | Task status, `ai-chair` logs, group lag, `inspect.sh` | Verify parser/explainer consumers and matching models; deadlines may yield a fallback or terminal timeout. Don't claim LLM success from a template. |
| OOM or restart loop | `docker inspect CONTAINER --format '{{.State.OOMKilled}}'`, `free -h`, `df -h`, `docker stats` | Stop optional Ollama first; reduce test load, enlarge EC2 if approved. Don't delete volumes or unrelated Docker images. |
| Public URL times out | EC2 state, public IP, route table, attached SGs | SG: 80 public; SSH only your current IP/32. Confirm Internet Gateway route and public subnet. Stop/start may change the IP. |
| SSH denied | EC2 key-pair name and local key path | Ubuntu username is `ubuntu`; key mode 400. Update the source /32 if your IP changed. Do not open SSH worldwide. |
| JMeter cannot connect | `curl -I PUBLIC_URL`, runner run.json, JMeter log | Supply the verified public origin with correct HTTP/HTTPS port. Don't use localhost, VPC IPs, a stale EC2 IP, or the AWS console URL. |
| JMeter login fails | Run one public login, inspect status without logging credentials | Seed accounts use the generated production DEMO_PASSWORD, not password123. Use --password-file. |
| Booking test gets 409s | Worker traces, listing availability | Use a fresh disposable listing each run; don't repeat the plan's original date slots on the same property. |
| Booking 202 but no reservation yet | `manage.sh lag`, `dc.sh logs booking-worker`, polling `/bookings/get` | 202 means accepted into Kafka. Confirm a later PENDING/REJECTED event and database row before claiming success. |
| Seed refuses to rerun | MySQL counts from inspect.sh | This protects existing data. Inspect/restore a partial database rather than invoking the destructive development loader. |

Replace `dc.sh` above with `sudo bash deploy/aws/dc.sh`. Avoid plain `docker compose up`: that selects the
developer file and publishes internal ports. Full rendered Compose configuration contains secrets; use
`dc.sh config --quiet` for validation and never show expanded configuration on screen.

For a booking-worker outage rehearsal, use a fresh disposable listing, stop only the worker, submit one request,
show lag, then run `dc.sh start booking-worker` and poll until its decision arrives. Always restart the worker
before leaving the rehearsal. Debug agent delay/invalid-output scenarios are intentionally disabled in this stack.
