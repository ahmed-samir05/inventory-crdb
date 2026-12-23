# ERD

```mermaid
erDiagram
  CUSTOMERS ||--o{ ORDERS : places
  ORDERS ||--|{ ORDER_ITEMS : contains
  PRODUCTS ||--o{ ORDER_ITEMS : "sold as"
  WAREHOUSES ||--o{ ORDER_ITEMS : "ships from"
  PRODUCTS ||--o{ INVENTORY : "stocked as"
  WAREHOUSES ||--o{ INVENTORY : holds
  CUSTOMERS { uuid id PK
    string name
    string email UK }
  PRODUCTS { uuid id PK
    string sku UK
    string name
    decimal price }
  WAREHOUSES { uuid id PK
    string name UK
    string region }
  INVENTORY { uuid product_id PK,FK
    uuid warehouse_id PK,FK
    int8 quantity "CHECK >= 0" }
  ORDERS { uuid id PK
    uuid customer_id FK
    string status
    decimal total }
  ORDER_ITEMS { uuid order_id PK,FK
    uuid product_id PK,FK
    uuid warehouse_id PK,FK
    int8 quantity
    decimal unit_price }
  IDEMPOTENCY_KEYS { string key PK
    jsonb response }
```
`IDEMPOTENCY_KEYS` is standalone (keyed by the client-supplied `Idempotency-Key`).

## Distribution design choices
- Random UUID PKs (no sequences) avoid write hot spots; inserts spread across ranges.
- `inventory` PK `(product_id, warehouse_id)`: one stock row per product/warehouse, so orders for different products never contend.
- Conditional `UPDATE ... WHERE quantity >= n` + `CHECK (quantity >= 0)` prevents overselling under concurrency.
- 3x replication (Raft); tables pre-split and scattered across the 4 nodes.
