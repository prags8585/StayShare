# Event contracts

**Source of truth:** `main.md` Section 6 (envelope, topics, payload fields, keys, consumer groups).
**Enforced in code:** `shared/stayshare_common/envelope.py` and `shared/stayshare_common/topics.py`
(`REQUIRED_PAYLOAD_FIELDS`, `default_key`). Topic creation: `infra/kafka/create_topics.sh`.
**One valid example per topic:** `scripts/samples/<topic>.json` (`make event TOPIC=<topic>` publishes it).

Changing any of these is a contract PR: update `main.md`, `topics.py`, `create_topics.sh` and the sample together;
`shared/tests` fails if they drift apart.
