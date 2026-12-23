# Commercial Store Inventory System (CockroachDB v23.1)

4-node CockroachDB cluster + HAProxy + FastAPI (psycopg3).

## Run
```bash
docker compose up -d                 # 4 nodes, init, schema, splits, HAProxy
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cd app && uvicorn main:app --port 8000   # API docs: http://localhost:8000/docs
```
Consoles: DB `http://localhost:8080`, HAProxy `http://localhost:8404`.

## Fault tolerance
| Requirement | Where |
|---|---|
| Retry on serialization failure | `db.run_tx`: retries SQLSTATE 40001 with exponential backoff + jitter |
| Idempotent sends | `POST /orders` needs `Idempotency-Key`; key + stock change commit atomically, replays return the stored response |
| Connection failover | App talks to HAProxy (health-checks `/health?ready=1`, drops sessions on dead nodes); pool validates connections; `run_tx` retries on connection errors |

## Stress tests
1. **Concurrent inserts + load:** `python scripts/loadtest.py --orders 2000 --concurrency 50`
   (20% of orders are sent twice concurrently with the same key; output verifies zero overselling and shows orders per node).
2. **Node failure:** start the load test, then `docker compose stop crdb2` mid-run. Expect 0 failed requests (maybe a latency bump), HAProxy shows crdb2 DOWN, console shows ranges under-replicated. `docker compose start crdb2` to recover.
3. **Utilisation:** `docker compose exec crdb1 ./cockroach sql --insecure -f /dev/stdin < scripts/node_stats.sql` (lease holders per node), plus the DB Console's SQL Queries/CPU graphs per node.

## API
`POST /products /warehouses /customers /inventory /orders` · `GET /products/{id}/stock /orders/{id} /health`
