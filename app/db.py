import logging, os, random, time
import psycopg
from psycopg import errors
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

log = logging.getLogger("db")
# Always connect through HAProxy (load balancing + health-checked failover).
DSN = os.getenv(
    "DATABASE_URL",
    "postgresql://root@localhost:26257/inventory?sslmode=disable"
    "&connect_timeout=5&application_name=inventory_api",
)

pool = ConnectionPool(
    DSN, min_size=4, max_size=int(os.getenv("POOL_MAX", "20")), open=False,
    timeout=10, max_lifetime=300,
    check=ConnectionPool.check_connection,       # drop dead conns after node failure
    kwargs={"row_factory": dict_row, "autocommit": False},
)


class Retry(Exception): """Raised by tx code to force a retry (e.g. idempotency race)."""
class OutOfStock(Exception): pass
class NotFound(Exception): pass
class TxFailed(Exception): """Retries exhausted."""


def run_tx(fn, max_retries: int = 10):
    """Run fn(conn) in one transaction. Commits on return, rolls back on error.
    Retries on: serialization failures (SQLSTATE 40001 and other txn rollbacks),
    explicit Retry, and connection errors (failover: a new conn is taken from
    the pool, HAProxy routes it to a live node). Retrying after a connection
    loss is safe because order creation is idempotent (see main.py)."""
    last = None
    for attempt in range(max_retries):
        try:
            with pool.connection() as conn:
                return fn(conn)
        except (errors.SerializationFailure, errors.TransactionRollback, Retry) as e:
            last, kind = e, "serialization/conflict"
        except (PoolTimeout, psycopg.OperationalError, psycopg.InterfaceError) as e:
            last, kind = e, "connection"
        log.warning("tx retry (%s) attempt %d/%d: %s", kind, attempt + 1, max_retries, last)
        time.sleep(min(2.0, 0.05 * 2 ** attempt) * random.uniform(0.5, 1.5))  # backoff+jitter
    raise TxFailed(str(last)) from last
