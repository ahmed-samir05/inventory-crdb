-- Pre-split + scatter so load is spread over all nodes from the start.
USE inventory;
ALTER TABLE orders           SPLIT AT SELECT gen_random_uuid() FROM generate_series(1, 11);
ALTER TABLE order_items      SPLIT AT SELECT gen_random_uuid() FROM generate_series(1, 11);
ALTER TABLE inventory        SPLIT AT SELECT gen_random_uuid() FROM generate_series(1, 11);
ALTER TABLE idempotency_keys SPLIT AT SELECT gen_random_uuid()::STRING FROM generate_series(1, 11);
ALTER TABLE orders SCATTER;
ALTER TABLE order_items SCATTER;
ALTER TABLE inventory SCATTER;
ALTER TABLE idempotency_keys SCATTER;
