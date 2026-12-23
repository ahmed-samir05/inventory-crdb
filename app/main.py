import uuid
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import List

import psycopg
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb

import db


@asynccontextmanager
async def lifespan(app):
    db.pool.open(wait=False)      # app starts even if DB is briefly unavailable
    yield
    db.pool.close()


app = FastAPI(title="Store Inventory API", lifespan=lifespan)


def run(fn):
    try:
        return db.run_tx(fn)
    except db.OutOfStock as e:
        raise HTTPException(409, str(e))
    except db.NotFound as e:
        raise HTTPException(404, str(e))
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "already exists")
    except psycopg.errors.ForeignKeyViolation:
        raise HTTPException(422, "referenced row does not exist")
    except db.TxFailed as e:
        raise HTTPException(503, f"database unavailable, retry later: {e}")


# ---------- models ----------
class ProductIn(BaseModel):
    sku: str
    name: str
    price: Decimal = Field(ge=0)

class WarehouseIn(BaseModel):
    name: str
    region: str

class CustomerIn(BaseModel):
    name: str
    email: str

class StockIn(BaseModel):
    product_id: uuid.UUID
    warehouse_id: uuid.UUID
    quantity: int = Field(gt=0)

class ItemIn(BaseModel):
    product_id: uuid.UUID
    warehouse_id: uuid.UUID
    quantity: int = Field(gt=0)

class OrderIn(BaseModel):
    customer_id: uuid.UUID
    items: List[ItemIn] = Field(min_length=1)


# ---------- simple CRUD ----------
def insert_one(sql, params):
    def tx(conn):
        cur = conn.execute(sql, params)
        return {k: str(v) for k, v in cur.fetchone().items()}
    return run(tx)

@app.post("/products", status_code=201)
def create_product(p: ProductIn):
    return insert_one("INSERT INTO products (sku,name,price) VALUES (%s,%s,%s) RETURNING id",
                      (p.sku, p.name, p.price))

@app.post("/warehouses", status_code=201)
def create_warehouse(w: WarehouseIn):
    return insert_one("INSERT INTO warehouses (name,region) VALUES (%s,%s) RETURNING id",
                      (w.name, w.region))

@app.post("/customers", status_code=201)
def create_customer(c: CustomerIn):
    return insert_one("INSERT INTO customers (name,email) VALUES (%s,%s) RETURNING id",
                      (c.name, c.email))

@app.post("/inventory")
def add_stock(s: StockIn):
    """Add stock (upsert). Not idempotent by itself: use a unique restock per call."""
    def tx(conn):
        cur = conn.execute(
            """INSERT INTO inventory (product_id, warehouse_id, quantity)
               VALUES (%s,%s,%s)
               ON CONFLICT (product_id, warehouse_id)
               DO UPDATE SET quantity = inventory.quantity + excluded.quantity, updated_at = now()
               RETURNING quantity""", (s.product_id, s.warehouse_id, s.quantity))
        return {"quantity": cur.fetchone()["quantity"]}
    return run(tx)

@app.get("/products/{product_id}/stock")
def get_stock(product_id: uuid.UUID):
    def tx(conn):
        rows = conn.execute(
            """SELECT w.id AS warehouse_id, w.name, i.quantity FROM inventory i
               JOIN warehouses w ON w.id = i.warehouse_id WHERE i.product_id = %s""",
            (product_id,)).fetchall()
        if not rows:
            raise db.NotFound("no stock rows for product")
        return {"product_id": str(product_id), "total": sum(r["quantity"] for r in rows),
                "warehouses": [{**r, "warehouse_id": str(r["warehouse_id"])} for r in rows]}
    return run(tx)

@app.get("/orders/{order_id}")
def get_order(order_id: uuid.UUID):
    def tx(conn):
        o = conn.execute("SELECT id, customer_id, status, total, created_at FROM orders WHERE id=%s",
                         (order_id,)).fetchone()
        if not o:
            raise db.NotFound("order not found")
        items = conn.execute("SELECT product_id, warehouse_id, quantity, unit_price FROM order_items "
                             "WHERE order_id=%s", (order_id,)).fetchall()
        return {k: str(v) for k, v in o.items()} | {
            "items": [{k: str(v) for k, v in i.items()} for i in items]}
    return run(tx)

@app.get("/health")
def health():
    return run(lambda conn: {"status": "ok",
               "node": conn.execute("SELECT crdb_internal.node_id() AS n").fetchone()["n"]})


# ---------- the core transaction: place an order ----------
@app.post("/orders", status_code=201)
def place_order(o: OrderIn, idempotency_key: str = Header(...)):
    """Atomically reserves stock and creates the order.
    Idempotency-Key header: replaying the same key returns the original response
    and never decrements stock twice (check + insert happen in the same txn)."""

    def tx(conn):
        cur = conn.cursor()
        cur.execute("SELECT response FROM idempotency_keys WHERE key = %s", (idempotency_key,))
        prev = cur.fetchone()
        if prev:
            return {**prev["response"], "replayed": True}

        node = cur.execute("SELECT crdb_internal.node_id() AS n").fetchone()["n"]
        order_id, total, lines = uuid.uuid4(), Decimal(0), []
        # consistent lock order -> fewer conflicts between concurrent orders
        for it in sorted(o.items, key=lambda i: (str(i.product_id), str(i.warehouse_id))):
            p = cur.execute("SELECT price FROM products WHERE id = %s", (it.product_id,)).fetchone()
            if not p:
                raise db.NotFound(f"product {it.product_id} not found")
            # conditional decrement: never goes below zero, no read-modify-write race
            r = cur.execute(
                """UPDATE inventory SET quantity = quantity - %s, updated_at = now()
                   WHERE product_id = %s AND warehouse_id = %s AND quantity >= %s
                   RETURNING quantity""",
                (it.quantity, it.product_id, it.warehouse_id, it.quantity)).fetchone()
            if not r:
                raise db.OutOfStock(f"insufficient stock for product {it.product_id}")
            total += p["price"] * it.quantity
            lines.append((it, p["price"]))

        cur.execute("INSERT INTO orders (id, customer_id, total) VALUES (%s,%s,%s)",
                    (order_id, o.customer_id, total))
        cur.executemany(
            "INSERT INTO order_items (order_id, product_id, warehouse_id, quantity, unit_price) "
            "VALUES (%s,%s,%s,%s,%s)",
            [(order_id, i.product_id, i.warehouse_id, i.quantity, price) for i, price in lines])

        resp = {"order_id": str(order_id), "total": str(total), "status": "confirmed",
                "served_by_node": node, "replayed": False}
        cur.execute("INSERT INTO idempotency_keys (key, response) VALUES (%s,%s) "
                    "ON CONFLICT (key) DO NOTHING", (idempotency_key, Jsonb(resp)))
        if cur.rowcount == 0:        # concurrent duplicate won the race -> retry, will replay
            raise db.Retry()
        return resp

    return run(tx)
