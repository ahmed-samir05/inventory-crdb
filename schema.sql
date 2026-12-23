CREATE DATABASE IF NOT EXISTS inventory;
USE inventory;

-- UUID primary keys (random) spread writes across ranges/nodes: no hot spots.
CREATE TABLE IF NOT EXISTS customers (
  id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name       STRING NOT NULL,
  email      STRING NOT NULL UNIQUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS products (
  id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  sku        STRING NOT NULL UNIQUE,
  name       STRING NOT NULL,
  price      DECIMAL(12,2) NOT NULL CHECK (price >= 0),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS warehouses (
  id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name   STRING NOT NULL UNIQUE,
  region STRING NOT NULL
);

-- Stock per (product, warehouse). quantity CHECK guarantees no overselling.
CREATE TABLE IF NOT EXISTS inventory (
  product_id   UUID NOT NULL REFERENCES products(id),
  warehouse_id UUID NOT NULL REFERENCES warehouses(id),
  quantity     INT8 NOT NULL CHECK (quantity >= 0),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (product_id, warehouse_id)
);

CREATE TABLE IF NOT EXISTS orders (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  customer_id UUID NOT NULL REFERENCES customers(id),
  status      STRING NOT NULL DEFAULT 'confirmed',
  total       DECIMAL(14,2) NOT NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  INDEX orders_by_customer (customer_id)
);

CREATE TABLE IF NOT EXISTS order_items (
  order_id     UUID NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  product_id   UUID NOT NULL REFERENCES products(id),
  warehouse_id UUID NOT NULL REFERENCES warehouses(id),
  quantity     INT8 NOT NULL CHECK (quantity > 0),
  unit_price   DECIMAL(12,2) NOT NULL,
  PRIMARY KEY (order_id, product_id, warehouse_id)
);

-- Idempotency: one row per client request key, stores the original response.
CREATE TABLE IF NOT EXISTS idempotency_keys (
  key        STRING PRIMARY KEY,
  response   JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Replicate every range 3 ways: survives loss of any single node.
ALTER DATABASE inventory CONFIGURE ZONE USING num_replicas = 3;
