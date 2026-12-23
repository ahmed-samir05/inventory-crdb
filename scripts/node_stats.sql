-- Run: cockroach sql --insecure --host=localhost:26257 -f scripts/node_stats.sql
USE inventory;
SELECT lease_holder, count(*) AS ranges_led FROM [SHOW RANGES FROM TABLE orders] GROUP BY 1 ORDER BY 1;
SELECT lease_holder, count(*) AS ranges_led FROM [SHOW RANGES FROM TABLE inventory] GROUP BY 1 ORDER BY 1;
SELECT node_id, address, is_live FROM crdb_internal.gossip_nodes ORDER BY 1;
