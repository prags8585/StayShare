| what | n | p50 ms | p95 ms | max ms |
|---|---|---|---|---|
| request -> second browser sees the dates (booking through Kafka and the worker) | 20 | 93.5 | 136.0 | 136.0 |
| event produced -> frame written to the socket (server side, same VM clock) | 20 | 10.0 | 18.0 | 18.0 |
| message send (HTTP) -> receiver's thread frame | 40 | 58.3 | 69.0 | 69.2 |
| message event produced -> frame written (server side) | 40 | 5.0 | 8.0 | 10.0 |

Reconnect (open + resubscribe): 13.9 ms

| check | result |
|---|---|
| watcher saw dates without refresh | PASS |
| property channel hides who and price | PASS |
| availability lists booked dates | PASS |
| stale submit rejected 409 with message | PASS |
| duplicate send one message stored | PASS |
| duplicate send one notification | PASS |
| outsider cannot read thread | PASS |
| outsider cannot listen to thread | PASS |
| duplicate review create one document | PASS |
| duplicate review create one notification | PASS |
| second review 409 | PASS |
| non guest 403 | PASS |
| rating 6 is 400 | PASS |
| rating updater applied review once | PASS |
| host can respond | PASS |
| no replay of old events on reconnect | PASS |
| state refetch shows missed booking | PASS |
| pushes resume after reconnect | PASS |
