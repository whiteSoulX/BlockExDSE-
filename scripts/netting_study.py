"""B-09 (FR-16), first step: how much cash and how many shares netting would save, measured on the trades on the ledger.

The prototype settles every trade on its own (gross). This script changes nothing: it reads the settled trades from the
chain and works out what would have had to move if each trader's buys and sells inside a time window had been offset
first. Run it while the system is still up, after there has been trading (for example after scripts/load_test.py):
    python scripts/netting_study.py

Netting here is multilateral: in each window every trader pays or receives only the net amount. Commission is left out.
The result depends entirely on who traded with whom, so synthetic load gives an illustration, not a DSE estimate.
"""
import argparse
import json
import time
from collections import defaultdict
from pathlib import Path

from _client import ROOT  # noqa: F401  (also puts edge/ on the path and picks the project's Python)
from audit import _events
from contract_client import ContractClient


def read_trades(cl):
    """Every settled trade as (time in seconds, buyer, seller, ticker, quantity, value)."""
    orders, trades, times = {}, [], {}
    for block, _, name, a, _ in _events(cl):
        if name == "OrderPlaced":
            orders[a["id"]] = (a["trader"], a["ticker"])
        elif name == "TradeSettled":
            if block not in times:
                times[block] = cl.w3.eth.get_block(block)["timestamp"]
            buyer, ticker = orders[a["buyId"]]
            seller = orders[a["sellId"]][0]
            trades.append((times[block], buyer, seller, ticker, a["qty"], a["qty"] * a["price"]))
    return trades


def net(trades, window):
    """What has to move when trades in the same `window` seconds are offset (0 = each trade on its own)."""
    groups = defaultdict(list)
    for i, t in enumerate(trades):
        groups[i if window == 0 else t[0] // window if window > 0 else 0].append(t)
    cash = shares = 0
    for group in groups.values():
        money, stock = defaultdict(int), defaultdict(int)
        for _, buyer, seller, ticker, qty, value in group:
            money[buyer] -= value
            money[seller] += value
            stock[buyer, ticker] += qty
            stock[seller, ticker] -= qty
        cash += sum(-v for v in money.values() if v < 0)
        shares += sum(v for v in stock.values() if v > 0)
    return len(groups), cash, shares


def saved(gross, netted):
    return round(100 * (1 - netted / gross), 1) if gross else 0.0


def main():
    ap = argparse.ArgumentParser(description="B-09 netting study (reads the ledger, changes nothing)")
    ap.add_argument("--windows", default="10,60,300", help="window lengths in seconds")
    ap.add_argument("--out", default=str(ROOT / "benchmark_results" / "netting"))
    a = ap.parse_args()

    trades = read_trades(ContractClient("DSE"))
    if not trades:
        raise SystemExit("There are no trades on the ledger yet. Run scripts/load_test.py first.")
    _, gross_cash, gross_shares = net(trades, 0)
    windows = [(f"{int(w)} s", int(w)) for w in a.windows.split(",") if int(w) > 0] + [("whole run", -1)]
    rows = [{"window": "none (gross)", "windows": len(trades), "cash_bdt": gross_cash / 100, "cash_saved_pct": 0.0,
             "shares": gross_shares, "shares_saved_pct": 0.0}]
    for label, seconds in windows:
        count, cash, shares = net(trades, seconds)
        rows.append({"window": label, "windows": count, "cash_bdt": cash / 100, "cash_saved_pct": saved(gross_cash, cash),
                     "shares": shares, "shares_saved_pct": saved(gross_shares, shares)})

    traders = {t for row in trades for t in row[1:3]}
    print(f"{len(trades)} DSE trades between {len(traders)} traders\n")
    print(f"{'window':<14}{'cash to move (Tk)':>20}{'saved':>8}{'shares to move':>17}{'saved':>8}")
    for r in rows:
        print(f"{r['window']:<14}{r['cash_bdt']:>20,.2f}{r['cash_saved_pct']:>7}%{r['shares']:>17,}{r['shares_saved_pct']:>7}%")

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"netting-{time.strftime('%Y%m%d-%H%M%S')}.json"
    meta = {"data": "trades on this prototype's ledger, not DSE data", "trades": len(trades), "traders": len(traders),
            "seconds_from_first_to_last_trade": trades[-1][0] - trades[0][0], "commission": "left out"}
    path.write_text(json.dumps({"meta": meta, "results": rows}, indent=2), encoding="utf-8")
    print(f"\nSaved {path}")


if __name__ == "__main__":
    main()
