"""B-10 (NFR-08): load test. Sends a stream of signed orders from many investors and reports throughput and latency.

Start the system without the visual pause, then run this in a second terminal:
    python run.py --demo-delay 0
    python scripts/load_test.py                         # rates 1, 2, 4, 8, 16 orders/s for 30 s each, then a burst

THE ORDERS ARE SYNTHETIC. They are shaped like a market (random arrival times, a few popular stocks, many small and a
few large orders, prices near the last price, some market orders, cancels and bad orders) but they are NOT DSE data.
Everything runs on one computer, so the numbers describe this prototype on that computer, not an exchange.

Latency is counted from the moment an order was DUE to be sent until the gateway finished with it (resting on the book,
settled, held or rejected), so time spent waiting in a queue is included.
"""
import argparse
import csv
import json
import math
import os
import platform
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from _client import KEYS, ROOT, S, call, cancel, login, market_info, new_key, sign_order

DONE = ("open", "partial", "settled", "rejected", "held", "cancelled", "part_filled")


def investors(n):
    """Practice accounts made through quick start (at most 30 a minute, so wait when the gateway says so)."""
    out = []
    while len(out) < n:
        key, address = new_key()
        s, j = call("/api/auth/quickstart", {"name": f"Load {len(out) + 1}", "wallet": address})
        if s == 429:
            print(f"  {len(out)} of {n} investors ready; waiting for the sign-up limit ...")
            time.sleep(20)
            continue
        if s != 200:
            raise SystemExit(f"Could not create a test investor: {j.get('detail', s)}")
        KEYS[j["token"]] = key
        out.append({"token": j["token"], "wallet": address})
    return out


def make_plan(rng, info, users, count, rate):
    """One step of load: when each order is due and what it is. rate 0 = all at once (burst)."""
    names = list(info["tickers"])
    weights = [1 / (i + 1) for i in range(len(names))]                     # a few stocks get most of the orders
    snap = call("/api/market/DSE")[1]["tickers"]
    tick, at, plan = info["tick"], 0.0, []
    for _ in range(count):
        at += rng.expovariate(rate) if rate else 0.0                       # random (Poisson) arrivals
        name = rng.choices(names, weights)[0]
        cfg, last = info["tickers"][name], snap[name].get("last") or info["tickers"][name]["ref"]
        side = rng.choice(["BUY", "SELL"])
        qty = max(1, int(rng.lognormvariate(math.log(10), 1.3)))           # many small orders, a few large ones
        qty = min(qty, 100 if side == "SELL" else 2000)
        otype = "MARKET" if rng.random() < 0.15 else "LIMIT"
        price = round(last * (1 + rng.gauss(0, 0.005)) / tick) * tick
        price = min(max(price, cfg["lo"]), cfg["hi"])
        kind = "order"
        if otype == "MARKET":
            price = cfg["hi"] if side == "BUY" else cfg["lo"]
        roll = rng.random()
        if roll < 0.02:
            kind, otype, price = "bad", "LIMIT", cfg["hi"] + 50 * tick    # outside the price band: must be refused
        elif roll < 0.10:
            kind = "cancel"
        plan.append({"at": at, "kind": kind, "user": rng.choice(users), "ticker": name, "side": side, "qty": qty,
                     "price": price, "otype": otype})
    return plan


def send(item, start, resting):
    """Sends one order (or cancel) when it is due."""
    due = start + item["at"]
    time.sleep(max(0.0, due - time.time()))
    user = item["user"]
    if item["kind"] == "cancel":
        try:
            token, oid = resting.pop()
        except IndexError:
            item["kind"] = "order"                                        # nothing of ours to cancel yet
        else:
            s, _ = cancel(token, oid)
            return {"kind": "cancel", "status": "cancelled" if s == 200 else "too_late",
                    "ms": (time.time() - due) * 1000}
    o = sign_order(KEYS[user["token"]], "DSE", user["wallet"], item["ticker"], item["side"], item["qty"], item["price"],
                   item["otype"])
    body = {k: o[k] for k in ("market", "ticker", "qty", "price", "side", "otype", "expiry", "sig")} | {"nonce": str(o["nonce"])}
    s, j = call("/api/order", body, token=user["token"])
    if s != 200:
        return {"kind": item["kind"], "status": "http_" + str(s), "error": str(j.get("detail")), "due": due}
    return {"kind": item["kind"], "id": j["id"], "token": user["token"], "due": due}


def collect(results, resting, limit):
    """Waits until the gateway has finished every order, then reads when each one finished."""
    waiting = [r for r in results if "id" in r]
    end = time.time() + limit
    while waiting and time.time() < end:
        still = []
        for r in waiting:
            _, o = call(f"/api/orders/{r['id']}", token=r["token"])
            if o.get("status") not in DONE:
                still.append(r)
                continue
            finished = min(t for name, t in o["stages"].items() if name in DONE) if any(n in DONE for n in o["stages"]) \
                else o["ts"] + o.get("total_ms", 0)
            r.update(status=o["status"], error=o.get("error", ""), tier=(o.get("risk") or {}).get("level", ""),
                     ms=finished - r["due"] * 1000, finished=finished / 1000)
            if o["status"] in ("open", "partial") and random.random() < 0.5:
                resting.append((r["token"], r["id"]))
        waiting = still
        if waiting:
            time.sleep(0.5)
    for r in waiting:
        r["status"] = "unfinished"


def percentile(values, p):
    if not values:
        return 0.0
    v = sorted(values)
    return v[min(len(v) - 1, max(0, math.ceil(p / 100 * len(v)) - 1))]


def run_step(label, rate, plan, resting, limit):
    start = time.time() + 0.5
    with ThreadPoolExecutor(max_workers=64) as pool:
        results = list(pool.map(lambda item: send(item, start, resting), plan))
    collect(results, resting, limit)
    orders = [r for r in results if r["kind"] != "cancel" and "finished" in r]
    ms = [r["ms"] for r in orders]
    span = max((r["finished"] for r in orders), default=start) - start
    status = Counter(r["status"] for r in results)
    row = {"step": label, "offered_per_s": rate or "all at once", "sent": len(results),
           "finished_orders": len(orders), "throughput_per_s": round(len(orders) / span, 2) if span > 0 else 0,
           "p50_ms": round(percentile(ms, 50)), "p95_ms": round(percentile(ms, 95)), "p99_ms": round(percentile(ms, 99)),
           "settled": status["settled"], "resting": status["open"] + status["partial"] + status["part_filled"],
           "rejected": status["rejected"], "held": status["held"], "cancels": status["cancelled"],
           "escalated": sum(r.get("tier") == "ESCALATED" for r in orders),
           "errors": sum(n for s, n in status.items() if s.startswith("http_")) + status["unfinished"]}
    reasons = Counter((r.get("error") or "")[:80] for r in results if r["status"] == "rejected" or r["status"].startswith("http_"))
    print(f"{label:>8}  sent {row['sent']:>4}  throughput {row['throughput_per_s']:>6}/s  "
          f"p50 {row['p50_ms']:>6} ms  p95 {row['p95_ms']:>6} ms  p99 {row['p99_ms']:>6} ms  "
          f"settled {row['settled']}  rejected {row['rejected']}  errors {row['errors']}")
    return row, results, dict(reasons)


def main():
    ap = argparse.ArgumentParser(description="B-10 load test (synthetic orders)")
    ap.add_argument("--rates", default="1,2,4,8,16", help="offered orders per second, one step each")
    ap.add_argument("--seconds", type=int, default=30, help="length of each step")
    ap.add_argument("--burst", type=int, default=200, help="orders sent all at once in the last step (0 = skip)")
    ap.add_argument("--investors", type=int, default=30)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=str(ROOT / "benchmark_results" / "load"))
    a = ap.parse_args()

    s, top = call("/api/info")
    if s != 200:
        raise SystemExit("The system is not running. Start it with: python run.py --demo-delay 0")
    if top.get("demo_delay", 1):
        raise SystemExit("The visual pause between stages is on, so the numbers would be meaningless.\n"
                         "Stop the system and start it with: python run.py --demo-delay 0")
    info = market_info("DSE")
    rng = random.Random(a.seed)
    random.seed(a.seed)
    broker = login("broker@blockexdse.demo", "Broker@123")
    print(f"Creating {a.investors} test investors ...")
    users = investors(a.investors)
    steps = [(f"{r:g}/s", r, max(1, int(r * a.seconds))) for r in (float(x) for x in a.rates.split(",") if x.strip())]
    if a.burst:
        steps.append(("burst", 0, a.burst))

    resting, rows, detail, why = [], [], [], {}
    for label, rate, count in steps:
        row, results, reasons = run_step(label, rate, make_plan(rng, info, users, count, rate), resting,
                                         limit=600)
        rows.append(row)
        why[label] = reasons
        detail += [{"step": label, **{k: r.get(k, "") for k in ("kind", "id", "status", "tier", "ms", "error")}} for r in results]

    s, audit = call("/api/audit/DSE", token=broker)
    audit_ok = s == 200 and audit["ok"]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    name = "load-" + time.strftime("%Y%m%d-%H%M%S")
    meta = {"data": "synthetic orders, not DSE data", "date": time.strftime("%Y-%m-%d %H:%M"), "seed": a.seed,
            "seconds_per_step": a.seconds, "investors": a.investors, "cpus": os.cpu_count(),
            "platform": platform.platform(), "validators": top.get("validators"), "audit_passed": audit_ok}
    (out / f"{name}.json").write_text(json.dumps({"meta": meta, "steps": rows, "rejections": why}, indent=2), encoding="utf-8")
    with open(out / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["step", "kind", "id", "status", "tier", "ms", "error"])
        w.writeheader()
        w.writerows(detail)
    print("Audit of the whole market:", "PASS" if audit_ok else "FAIL")
    print(f"Saved {out / name}.json and .csv")
    failed = not audit_ok or any(r["errors"] for r in rows)
    print("LOAD TEST FAILED" if failed else "LOAD TEST COMPLETE")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
