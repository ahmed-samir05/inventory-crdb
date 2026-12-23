"""Load test: concurrent orders (incl. duplicate idempotency keys), then verifies
stock consistency and prints which DB nodes served the requests.
Usage: python scripts/loadtest.py --url http://localhost:8000 --orders 2000 --concurrency 50
Kill a node (docker stop inventory-crdb-crdb2-1) mid-run to demo failover."""
import argparse, asyncio, collections, random, statistics, time, uuid
import httpx


async def place(c, key, body):
    t = time.perf_counter()
    try:
        r = await c.post("/orders", json=body, headers={"Idempotency-Key": key})
        return r.status_code, (r.json() if r.content else {}), time.perf_counter() - t
    except httpx.HTTPError:
        return 0, {}, time.perf_counter() - t


async def main(a):
    lim = httpx.Limits(max_connections=a.concurrency * 3)
    async with httpx.AsyncClient(base_url=a.url, timeout=60, limits=lim) as c:
        wh = [(await c.post("/warehouses", json={"name": f"wh-{uuid.uuid4().hex[:6]}", "region": "eg"})).json()["id"]
              for _ in range(3)]
        cust = (await c.post("/customers", json={"name": "load", "email": f"{uuid.uuid4()}@t.io"})).json()["id"]
        prods = []
        for i in range(a.products):
            pid = (await c.post("/products", json={"sku": f"S-{uuid.uuid4().hex[:8]}", "name": f"P{i}", "price": "9.99"})).json()["id"]
            prods.append(pid)
            for w in wh:
                await c.post("/inventory", json={"warehouse_id": w, "product_id": pid, "quantity": a.stock})
        print(f"seeded {len(prods)} products x 3 warehouses, stock {a.stock} each")

        sold = {}                       # idempotency key -> (product, qty), counted once per key
        status, nodes, lat, replays = collections.Counter(), collections.Counter(), [], 0
        sem = asyncio.Semaphore(a.concurrency)

        async def one():
            nonlocal replays
            async with sem:
                p, w, q = random.choice(prods), random.choice(wh), random.randint(1, 3)
                body = {"customer_id": cust, "items": [{"product_id": p, "warehouse_id": w, "quantity": q}]}
                key = str(uuid.uuid4())
                calls = [place(c, key, body)]
                if random.random() < a.dup_rate:      # duplicate send, concurrently
                    calls.append(place(c, key, body))
                for code, js, dt in await asyncio.gather(*calls):
                    status[code] += 1; lat.append(dt)
                    if code == 201:
                        sold[key] = (p, q)
                        replays += js.get("replayed", False)
                        nodes[js.get("served_by_node")] += 1

        t0 = time.perf_counter()
        await asyncio.gather(*[one() for _ in range(a.orders)])
        el = time.perf_counter() - t0

        print(f"\n{a.orders} orders in {el:.1f}s  ({a.orders/el:.0f} orders/s)")
        print("status codes:", dict(status), "(0 = client-side error, 409 = out of stock)")
        print("replayed duplicates:", replays)
        print("orders per DB node (original writes):", dict(sorted(nodes.items(), key=lambda x: str(x))))
        lat.sort()
        print(f"latency p50={statistics.median(lat)*1000:.0f}ms p95={lat[int(len(lat)*.95)]*1000:.0f}ms max={lat[-1]*1000:.0f}ms")

        bad = 0
        for p in prods:
            sold_q = sum(q for (pp, q) in sold.values() if pp == p)
            total = (await c.get(f"/products/{p}/stock")).json()["total"]
            if total != a.stock * 3 - sold_q:
                bad += 1
        print("CONSISTENCY:", "OK - no overselling, no double-decrement" if bad == 0 else f"FAILED for {bad} products")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--orders", type=int, default=1000)
    ap.add_argument("--concurrency", type=int, default=50)
    ap.add_argument("--products", type=int, default=20)
    ap.add_argument("--stock", type=int, default=1000)
    ap.add_argument("--dup-rate", type=float, default=0.2)
    asyncio.run(main(ap.parse_args()))
